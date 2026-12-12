"""Business logic shared by every channel: HTTP, live voice, chat and buttons.

Nothing here knows about HTTP. Refusals raise GateRejection (with a status
code and an instruction that is safe to show to the operator or the model).
Every write goes through confirm_and_commit, which is gated and atomic.
"""
from __future__ import annotations

import functools
import hashlib
import inspect
import json
import re
import time
import uuid
from datetime import datetime, timedelta

from . import db, manuals, scope
from .dialog import Draft, apply_correction, compose_reply, seed_draft
from .gate import GateRejection, WriteGate
from .gemini import Understanding, gemini
from .intent import SEARCH_WORDS, extract
from .languages import HAZARD_LINES, normalise_language
from .metrics import record_event
from .notify import send_whatsapp
from .retrieval import Doc, Match, RetrievalService
from .safety import assess
from .settings import settings

SUPERVISOR_WHATSAPP = "+91900000000"
SUPERVISOR_NAME = "Duty Supervisor"

# One SQLite connection shared by worker threads. Writes are serialised with
# WRITE_LOCK and BEGIN IMMEDIATE so duplicate confirmations cannot double-spend.
WRITE_LOCK = db.DB_LOCK
conn = db.connect()
db.init_db(conn)
retriever = RetrievalService(conn)


# ----------------------------------------------------------------------------
# small helpers
# ----------------------------------------------------------------------------
def now_dt() -> datetime:
    return datetime.now()


def now() -> str:
    return now_dt().isoformat(timespec="seconds")


def elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def machine(machine_id: str | None) -> dict | None:
    if not machine_id:
        return None
    row = conn.execute(
        "SELECT * FROM machines WHERE id=? AND plant_id=?",
        (machine_id, settings.plant_id),
    ).fetchone()
    return dict(row) if row else None


def idempotency_key(session_id: str, digest: str) -> str:
    return hashlib.sha256(f"{session_id}|{digest}".encode()).hexdigest()


def usage_snapshot() -> tuple[int, int]:
    return (gemini.usage.tokens_in, gemini.usage.tokens_out)


def usage_delta(before: tuple[int, int]) -> tuple[int, int]:
    return (max(0, gemini.usage.tokens_in - before[0]),
            max(0, gemini.usage.tokens_out - before[1]))


def event(**kwargs) -> None:
    try:
        record_event(conn, **kwargs)
    except Exception:
        # Metrics must never break a safety or work-order flow.
        pass


def log_gate_block(code: str, *, session_id: str | None = None,
                   machine_id: str | None = None, transcript: str = "",
                   language: str | None = None, channel: str | None = None) -> None:
    """Record a refused write as evidence. Never raises."""
    try:
        lang = normalise_language(language) if language else None
        event(event="gate_block", session_id=session_id, machine_id=machine_id,
              outcome=code, hazard=(code == "hazard_active"),
              transcript=transcript or "", language=lang, channel=channel)
    except Exception:
        pass


_TRANSCRIPT_ARGS = ("transcript", "correction", "operator_words")


def log_gate_blocks(fn):
    """Log exactly one gate_block when `fn` raises GateRejection, then re-raise."""
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except GateRejection as exc:
            if not getattr(exc, "_gate_logged", False):
                exc._gate_logged = True
                try:
                    bound = sig.bind_partial(*args, **kwargs)
                    bound.apply_defaults()
                    a = bound.arguments
                    text = next((a[k] for k in _TRANSCRIPT_ARGS if a.get(k)), "")
                    lang = a.get("language")
                    sid = a.get("session_id")
                    if not lang and sid:
                        loaded = load_session(sid)
                        lang = (loaded or {}).get("intent", {}).get("language")
                    log_gate_block(exc.code, session_id=sid, machine_id=a.get("machine_id"),
                                   transcript=text, language=lang, channel=a.get("channel"))
                except Exception:
                    pass
            raise

    return wrapper


def intent_public(intent, language: str | None = None) -> dict:
    return {"machine_id": intent.machine_id, "machine_type": intent.machine_type,
            "symptoms": intent.symptoms, "danger": intent.danger,
            "priority": intent.priority, "confidence": intent.confidence,
            "language": language}


# ----------------------------------------------------------------------------
# Persistent sessions
# ----------------------------------------------------------------------------
def save_session(sid: str, sess: dict) -> None:
    current = now_dt()
    expires = current + timedelta(minutes=settings.session_ttl_minutes)
    with WRITE_LOCK:
        conn.execute(
            "INSERT OR REPLACE INTO sessions (session_id, plant_id, created_at, "
            "updated_at, expires_at, draft_json, intent_json, gate_json) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (sid, settings.plant_id, sess.get("created_at", now()),
             current.isoformat(timespec="seconds"), expires.isoformat(timespec="seconds"),
             json.dumps(sess["draft"].to_dict()), json.dumps(sess.get("intent", {})),
             json.dumps(sess["gate"].to_dict())),
        )
        conn.commit()


def load_session(sid: str | None) -> dict | None:
    if not sid:
        return None
    row = conn.execute(
        "SELECT * FROM sessions WHERE session_id=? AND plant_id=?",
        (sid, settings.plant_id),
    ).fetchone()
    if not row:
        return None
    if row["expires_at"] < now():
        delete_session(sid)
        return None
    return {
        "session_id": sid,
        "created_at": row["created_at"],
        "draft": Draft(**json.loads(row["draft_json"])),
        "intent": json.loads(row["intent_json"] or "{}"),
        "gate": WriteGate.from_dict(json.loads(row["gate_json"] or "{}")),
    }


def require_session(sid: str) -> dict:
    sess = load_session(sid)
    if not sess:
        raise GateRejection("session_not_found",
                            "Session not found or already committed. Report the fault again.",
                            404)
    return sess


def delete_session(sid: str) -> None:
    with WRITE_LOCK:
        conn.execute("DELETE FROM sessions WHERE session_id=?", (sid,))
        conn.commit()


def _hazard_rejection() -> GateRejection:
    return GateRejection(
        "hazard_active",
        "A safety hazard is active in this session. Stop the machine safely and "
        "step away. Start a new session only after the supervisor has made it safe.",
    )


# ----------------------------------------------------------------------------
# Safety
# ----------------------------------------------------------------------------
def record_escalation(*, session_id: str | None, machine_id: str | None,
                      reasons: list[str], transcript: str,
                      severity: str = "critical") -> dict:
    created = now()
    with WRITE_LOCK:
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                "INSERT INTO escalations (created_at, session_id, machine_id, "
                "reasons, transcript, supervisor_message_id, status, plant_id) "
                "VALUES (?,?,?,?,?,?, 'open', ?)",
                (created, session_id, machine_id, "; ".join(reasons),
                 transcript[:500], None, settings.plant_id),
            )
            escalation_id = cur.lastrowid
            body = (f"SAFETY ESCALATION #{escalation_id} [{severity}] "
                    f"{machine_id or 'unknown machine'}: {'; '.join(reasons)}. "
                    f"Operator said: {transcript[:180]}")
            notification = send_whatsapp(
                conn, SUPERVISOR_WHATSAPP, SUPERVISOR_NAME, body,
                commit=False, plant_id=settings.plant_id,
            )
            conn.execute(
                "UPDATE escalations SET supervisor_message_id=? WHERE id=?",
                (notification["id"], escalation_id),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return {
        "id": escalation_id, "machine_id": machine_id, "reasons": reasons,
        "status": "open", "created_at": created, "severity": severity,
        "supervisor_notification": notification,
    }


def latch_session_hazard(session_id: str, reasons: list[str], transcript: str,
                         machine_id: str | None = None) -> dict | None:
    """Create-or-load the session, latch its gate and escalate once.

    Returns the escalation, or None if this session was already latched.
    """
    sess = load_session(session_id)
    if sess is None:
        sess = {"created_at": now(),
                "draft": Draft(machine_id=machine_id or "UNKNOWN",
                               symptom="hazard reported"),
                "intent": {"machine_id": machine_id}, "gate": WriteGate()}
    gate: WriteGate = sess["gate"]
    if gate.hazard_active:
        return None
    gate.latch_hazard(reasons)
    save_session(session_id, sess)
    mid = machine_id or sess["draft"].machine_id
    mid = None if mid == "UNKNOWN" else mid
    return record_escalation(session_id=session_id, machine_id=mid,
                             reasons=reasons, transcript=transcript)


def escalate(session_id: str | None, reason: str, severity: str = "high",
             machine_id: str | None = None, transcript: str = "") -> dict:
    """Explicit escalation (model tool or supervisor request)."""
    sess = load_session(session_id) if session_id else None
    mid = machine_id or (sess["draft"].machine_id if sess else None)
    if mid == "UNKNOWN":
        mid = None
    esc = record_escalation(session_id=session_id, machine_id=mid,
                            reasons=[reason], transcript=transcript or reason,
                            severity=severity)
    if severity == "critical" and session_id:
        latch_session_hazard(session_id, [reason], transcript or reason, mid)
    event(event="escalate", session_id=session_id, machine_id=mid,
          outcome="escalated", hazard=severity == "critical", transcript=reason)
    return esc


def has_open_work_order(machine_id: str | None) -> bool:
    if not machine_id:
        return False
    row = conn.execute(
        "SELECT 1 FROM work_orders WHERE machine_id=? AND plant_id=? "
        "AND status='open' LIMIT 1", (machine_id, settings.plant_id),
    ).fetchone()
    return row is not None


def should_escalate(intent, machine_id: str | None) -> bool:
    """Hazards always stop work. Long downtime escalates only when no open
    work order already has a technician assigned."""
    if intent.danger:
        return True
    return not has_open_work_order(machine_id)


# ----------------------------------------------------------------------------
# Diagnose
# ----------------------------------------------------------------------------
def candidate_machines(machine_type: str | None) -> list[dict]:
    order = "ORDER BY (status='down') DESC, id"
    if machine_type:
        rows = conn.execute(
            f"SELECT id, name, status FROM machines WHERE type=? AND plant_id=? "
            f"{order} LIMIT 3", (machine_type, settings.plant_id)).fetchall()
    else:
        rows = conn.execute(
            f"SELECT id, name, status FROM machines WHERE plant_id=? "
            f"{order} LIMIT 3", (settings.plant_id,)).fetchall()
    return db.rows_to_dicts(rows)


def part_info(sku: str):
    if not sku:
        return None, ""
    row = conn.execute(
        "SELECT stock, name FROM parts WHERE sku=? AND plant_id=?",
        (sku, settings.plant_id),
    ).fetchone()
    if not row:
        return None, ""
    return row["stock"], row["name"]


def log_gap(session_id: str | None, machine_id: str | None,
            query: str, best_score: float) -> None:
    conn.execute(
        "INSERT INTO knowledge_gaps (plant_id, created_at, machine_id, query, "
        "best_score, session_id, resolved) VALUES (?,?,?,?,?,?,0)",
        (settings.plant_id, now(), machine_id, query[:500], best_score, session_id),
    )
    conn.commit()


@log_gate_blocks
def diagnose(*, transcript: str, confidence: float = 1.0,
             session_id: str | None = None, machine_id: str | None = None,
             hints: Understanding | None = None, started: float | None = None,
             usage_before: tuple[int, int] | None = None,
             language: str | None = None, channel: str = "http") -> dict:
    started = started if started is not None else time.perf_counter()
    lang = normalise_language(language)
    if session_id:
        existing = load_session(session_id)
        if existing and existing["gate"].hazard_active:
            raise _hazard_rejection()

    if usage_before is None:
        usage_before = usage_snapshot()
    intent = extract(transcript, confidence)
    if hints:
        if hints.machine_id and machine(hints.machine_id):
            intent.machine_id = hints.machine_id
            intent.machine_type = hints.machine_id.split("-")[0]
        for symptom in hints.symptoms:
            if symptom not in intent.symptoms:
                intent.symptoms.append(symptom)
        # Gemini may add a hazard, never remove one found by the rules.
        for danger in hints.danger:
            if danger not in intent.danger:
                intent.danger.append(danger)
        if hints.priority:
            intent.priority = hints.priority
    if machine_id:
        if not machine(machine_id):
            raise GateRejection("unknown_machine", f"Unknown machine: {machine_id}", 400)
        intent.machine_id = machine_id
        intent.machine_type = machine_id.split("-")[0].upper()

    m = machine(intent.machine_id)
    verdict = assess(intent, m)
    if verdict.escalate and should_escalate(intent, intent.machine_id):
        if session_id and intent.danger:
            escalation = latch_session_hazard(session_id, verdict.reasons, transcript,
                                              intent.machine_id)
        else:
            escalation = record_escalation(session_id=session_id,
                                           machine_id=intent.machine_id,
                                           reasons=verdict.reasons, transcript=transcript)
        event(event="escalate", session_id=session_id, machine_id=intent.machine_id,
              outcome="escalated", latency_ms=elapsed_ms(started),
              hazard=bool(intent.danger), transcript=transcript, language=lang)
        reply = HAZARD_LINES.get(lang, HAZARD_LINES["ta"]) if intent.danger else (
            "Idhu romba neram down ah irukku. Supervisor ku flag panren. "
            "A human supervisor has been alerted.")
        if intent.danger and lang == "ta":
            reply = ("Idhu safety issue. Naan supervisor ku udane flag panren, machine "
                     "la velai pannaadheenga. A human supervisor has been alerted.")
        return {
            "action": "escalate",
            "session_id": session_id if (session_id and intent.danger) else None,
            "reasons": verdict.reasons,
            "escalation": escalation,
            "writes_blocked": True,
            "reply": reply,
            "intent": intent_public(intent, lang),
        }

    # Scope guardrail (after hazards, so safety always runs first).
    verdict_scope = scope.classify(transcript, machine_id=intent.machine_id,
                                   symptoms=intent.symptoms)
    if verdict_scope != "in_scope":
        log_gate_block(verdict_scope, session_id=session_id, machine_id=intent.machine_id,
                       transcript=transcript, language=lang, channel=channel)
        return {
            "action": "none",
            "reason": verdict_scope,
            "reply": scope.reply(lang),
            "sources": [],
            "writes_blocked": True,
            "intent": intent_public(intent, lang),
        }

    threshold = settings.confidence_threshold
    if not machine_id and (not intent.has_clear_machine or confidence < threshold):
        candidates = candidate_machines(intent.machine_type)
        if len(candidates) != 1 or confidence < threshold:
            if candidates:
                opts = " ah, ".join(c["id"] for c in candidates[:2]) + " ah?"
                question = f"Enna machine? {opts}"
            else:
                question = "Enna machine sollunga? (eg CNC 3)"
            event(event="clarify", session_id=session_id, machine_id=intent.machine_id,
                  outcome="clarified", latency_ms=elapsed_ms(started),
                  transcript=transcript, language=lang)
            return {
                "action": "clarify",
                "question": question,
                "candidates": candidates,
                "writes_blocked": True,
                "intent": intent_public(intent, lang),
            }

    matches = retriever.search(search_text(transcript, intent.symptoms),
                               machine_type=intent.machine_type,
                               machine_id=intent.machine_id, top_k=3)
    manual_only = None
    if not matches:
        # No plant fix: the maker manual may still cover this fault. Its page is
        # a cited source, so the answer stays grounded; the gap is still logged
        # so the plant learns its own fix.
        manual_only = manual_match(intent, transcript)
        if manual_only:
            log_gap(session_id, intent.machine_id, transcript, retriever.last_best_score)
            matches = [manual_only[0]]
    if not matches:
        log_gap(session_id, intent.machine_id, transcript, retriever.last_best_score)
        event(event="refusal", session_id=session_id, machine_id=intent.machine_id,
              outcome="no_verified_fix", retrieval_status="no_verified_fix",
              latency_ms=elapsed_ms(started), transcript=transcript, language=lang)
        return {
            "action": "none",
            "reason": "no_verified_fix",
            "best_score": round(retriever.last_best_score, 3),
            "reply": ("Sorry, verified fix kidaikala. Naan guess panna "
                      "maatten. Supervisor ah koopdunga."),
            "sources": [],
            "writes_blocked": True,
            "retrieval_backend": retriever.backend_name,
            "intent": intent_public(intent, lang),
        }

    best = matches[0]
    stock, part_name = part_info(best.doc.part_sku)
    reply = compose_reply(best, stock, part_name)
    reply_backend = "template"
    contexts = [{"source": mm.doc.source, "fix": mm.doc.fix,
                 "manual_page": mm.doc.manual_page} for mm in matches]
    # Live calls let the voice model phrase the answer itself from the
    # returned sources; the extra text call would only add latency.
    if channel != "live" and retriever.gemini.available:
        try:
            grounded = retriever.gemini.grounded_answer(transcript, contexts)
        except Exception:
            grounded = None
        if grounded:
            answer, source_ids = grounded
            citations = "; ".join(contexts[i]["source"] for i in source_ids)
            reply = f"{answer} (Source: {citations})"
            reply_backend = "gemini"

    draft = seed_draft(intent, best, conn)
    sid = session_id or uuid.uuid4().hex[:8]
    sess = {"created_at": now(), "draft": draft,
            "intent": intent_public(intent, lang), "gate": WriteGate()}
    existing = load_session(sid)
    if existing:
        sess["created_at"] = existing["created_at"]
    save_session(sid, sess)

    sources = [{"kind": mm.doc.kind, "source": mm.doc.source,
                "score": round(mm.score, 3), "lexical": round(mm.lexical, 3),
                "semantic": round(mm.semantic, 3), "fix": mm.doc.fix,
                "manual_page": mm.doc.manual_page}
               for mm in matches]
    tokens_in, tokens_out = usage_delta(usage_before)
    event(event="diagnose", session_id=sid, machine_id=intent.machine_id,
          outcome="drafted", retrieval_status="manual_only" if manual_only else "ok",
          latency_ms=elapsed_ms(started), transcript=transcript, sources=sources,
          tokens_in=tokens_in,
          tokens_out=tokens_out, language=lang)
    return {
        "action": "diagnose",
        "session_id": sid,
        "reply": reply,
        "reply_backend": reply_backend,
        "retrieval_backend": retriever.backend_name,
        # "manual_only": no plant ticket/SOP matched; the fix is the maker manual page.
        "source_scope": "manual_only" if manual_only else "plant",
        "sources": sources,
        "stock": {"sku": best.doc.part_sku, "name": part_name, "remaining": stock}
        if best.doc.part_sku else None,
        "suggested_draft": draft.to_dict(),
        "draft_digest": draft.digest,
        "draft_version": draft.version,
        "readback_required": True,
        "writes_blocked": True,
        "intent": intent_public(intent, lang),
        # Maker manual page + previous fixes, shown beside the verified fix.
        "manual": manual_only[1] if manual_only
        else manual_for(draft.machine_id, transcript, intent.symptoms),
    }


# ----------------------------------------------------------------------------
# Read-back, correction, voice evidence
# ----------------------------------------------------------------------------
def _readback_payload(session_id: str, draft: Draft, digest: str, action: str) -> dict:
    return {"action": action, "session_id": session_id,
            "read_back": draft.read_back(), "readback_issued": True,
            "digest": digest, "version": draft.version, "draft": draft.to_dict()}


@log_gate_blocks
def issue_readback(session_id: str, *, spoken: bool = True) -> dict:
    sess = require_session(session_id)
    gate: WriteGate = sess["gate"]
    if gate.hazard_active:
        raise _hazard_rejection()
    digest = gate.issue_readback(sess["draft"], spoken=spoken)
    save_session(session_id, sess)
    return _readback_payload(session_id, sess["draft"], digest, "draft")


def mark_readback_spoken(session_id: str) -> bool:
    sess = load_session(session_id)
    if not sess or not sess["gate"].mark_readback_spoken():
        return False
    save_session(session_id, sess)
    return True


def mark_operator_input(session_id: str) -> bool:
    sess = load_session(session_id)
    if not sess or not sess["gate"].mark_operator_input():
        return False
    save_session(session_id, sess)
    return True


def gate_state(session_id: str) -> dict | None:
    sess = load_session(session_id)
    return sess["gate"].to_dict() if sess else None


@log_gate_blocks
def correct(session_id: str, correction: str, *, spoken: bool = True) -> dict:
    sess = require_session(session_id)
    draft: Draft = sess["draft"]
    gate: WriteGate = sess["gate"]
    if gate.hazard_active:
        raise _hazard_rejection()

    correction_intent = extract(correction, confidence=1.0)
    verdict = assess(correction_intent, machine(draft.machine_id))
    if verdict.escalate and should_escalate(correction_intent, draft.machine_id):
        gate.latch_hazard(verdict.reasons)
        save_session(session_id, sess)
        escalation = record_escalation(session_id=session_id, machine_id=draft.machine_id,
                                       reasons=verdict.reasons, transcript=correction)
        lang = normalise_language(sess.get("intent", {}).get("language"))
        event(event="escalate", session_id=session_id, machine_id=draft.machine_id,
              outcome="escalated", hazard=True, transcript=correction, language=lang)
        return {
            "action": "escalate",
            "session_id": session_id,
            "reasons": verdict.reasons,
            "escalation": escalation,
            "writes_blocked": True,
            "reply": ("Safety hazard detect aayiduchu. Supervisor alert "
                      "aanaar. Machine ah stop pannunga. Writes are blocked."),
        }

    apply_correction(draft, correction, conn)
    draft.version += 1
    gate.reset_for_correction()
    digest = gate.issue_readback(draft, spoken=spoken)
    save_session(session_id, sess)
    return _readback_payload(session_id, draft, digest, "correct")


# ----------------------------------------------------------------------------
# Commit (the only write path)
# ----------------------------------------------------------------------------
def committed_replay(key: str) -> dict | None:
    with WRITE_LOCK:
        row = conn.execute(
            "SELECT result_json FROM commits WHERE idempotency_key=?", (key,),
        ).fetchone()
    if not row:
        return None
    result = json.loads(row["result_json"])
    result["idempotent_replay"] = True
    return result


def commit_reply(wo_id: int, draft: Draft, reservation: dict | None,
                 notification: dict | None) -> str:
    if reservation:
        part = f"{draft.part_name} reserve pannachu"
    elif draft.part_sku:
        part = f"{draft.part_name} stock la illa, reserve aagala"
    else:
        part = "part thevai illa"
    notify = (f"{draft.technician} ku message anuppiduchu"
              if notification else "technician notification pending")
    return (f"Work order #{wo_id} create pannachu, {part}, {notify}. "
            "Repair mudinjadhum sollunga.")


@log_gate_blocks
def confirm_and_commit(session_id: str, digest: str | None, *,
                       machine_id: str | None = None, priority: str | None = None,
                       part_sku: str | None = None, via: str = "button",
                       operator_words: str = "", channel: str = "http") -> dict:
    key = idempotency_key(session_id, digest) if digest else None
    if key:
        replay = committed_replay(key)
        if replay:
            return replay

    sess = require_session(session_id)
    draft: Draft = sess["draft"]
    gate: WriteGate = sess["gate"]
    # On the HTTP path the request itself carries the operator's answer.
    if channel == "http" and via == "voice" and operator_words.strip():
        gate.mark_operator_input()
    gate.require_writable(draft, digest)
    gate.require_matching_fields(draft, machine_id=machine_id, priority=priority,
                                 part_sku=part_sku)
    gate.confirm(draft, digest, via=via, operator_words=operator_words)
    lang = normalise_language(sess.get("intent", {}).get("language"))

    with WRITE_LOCK:
        if key:
            replay = committed_replay(key)
            if replay:
                return replay
        try:
            conn.execute("BEGIN IMMEDIATE")
            created_dt = now_dt()
            created = created_dt.isoformat(timespec="seconds")
            cur = conn.execute(
                "INSERT INTO work_orders (created_at, machine_id, symptom, priority, "
                "technician, part_sku, manual_page, status, plant_id, language, "
                "source, session_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (created, draft.machine_id, draft.symptom, draft.priority,
                 draft.technician, draft.part_sku, draft.manual_page, "open",
                 settings.plant_id, lang, draft.source, session_id),
            )
            wo_id = cur.lastrowid

            reservation = None
            if draft.part_sku:
                cur = conn.execute(
                    "UPDATE parts SET stock=stock-1, reserved=reserved+1 "
                    "WHERE sku=? AND plant_id=? AND stock>0",
                    (draft.part_sku, settings.plant_id),
                )
                if cur.rowcount:
                    remaining = conn.execute(
                        "SELECT stock FROM parts WHERE sku=?", (draft.part_sku,)
                    ).fetchone()["stock"]
                    reservation = {"sku": draft.part_sku, "name": draft.part_name,
                                   "remaining": remaining, "status": "reserved"}

            conn.execute(
                "UPDATE machines SET status='down', down_since=COALESCE(down_since,?) "
                "WHERE id=? AND plant_id=? AND status!='down'",
                (created, draft.machine_id, settings.plant_id),
            )

            notification = None
            if draft.technician:
                tech = conn.execute(
                    "SELECT * FROM technicians WHERE name=? AND plant_id=?",
                    (draft.technician, settings.plant_id),
                ).fetchone()
                if tech:
                    part_text = ("No part needed" if not draft.part_sku else
                                 f"{draft.part_name} reserved" if reservation else
                                 f"{draft.part_name or 'part'} NOT reserved (out of stock)")
                    body_msg = (f"WO#{wo_id} {draft.machine_id}: {draft.symptom} "
                                f"[{draft.priority}]. Fix: {draft.fix} "
                                f"(ref {draft.source}). Part: {part_text}.")
                    notification = send_whatsapp(
                        conn, tech["whatsapp"], tech["name"], body_msg,
                        commit=False, plant_id=settings.plant_id,
                    )

            actions = [
                {"step": "work_order", "status": "done",
                 "label": f"Work order #{wo_id} created"},
                {"step": "reservation",
                 "status": "done" if reservation else "skipped",
                 "label": (f"{draft.part_name} reserved · {reservation['remaining']} left"
                           if reservation else
                           f"{draft.part_name or 'No part'} not reserved"
                           + (" · out of stock" if draft.part_sku else ""))},
                {"step": "notification",
                 "status": "done" if notification else "skipped",
                 "label": (f"Message sent to {draft.technician} ({notification['mode']})"
                           if notification else "No technician notification sent")},
            ]
            result = {
                "action": "committed",
                "session_id": session_id,
                "work_order": {
                    "id": wo_id, "machine_id": draft.machine_id,
                    "symptom": draft.symptom, "priority": draft.priority,
                    "technician": draft.technician, "part_sku": draft.part_sku,
                    "manual_page": draft.manual_page, "status": "open",
                    "created_at": created, "language": lang,
                },
                "reservation": reservation,
                "notification": notification,
                "actions": actions,
                "confirmation_digest": digest,
                "confirmed_via": via,
                "reply": commit_reply(wo_id, draft, reservation, notification),
            }
            if not key:
                raise GateRejection("readback_required", "Read-back digest missing.")
            conn.execute(
                "INSERT INTO commits (idempotency_key, session_id, draft_digest, "
                "created_at, result_json, plant_id) VALUES (?,?,?,?,?,?)",
                (key, session_id, digest, created, json.dumps(result), settings.plant_id),
            )
            elapsed_s = None
            try:
                elapsed_s = (created_dt - datetime.fromisoformat(
                    sess["created_at"])).total_seconds()
            except (KeyError, ValueError, TypeError):
                pass
            record_event(
                conn, event="commit", session_id=session_id,
                machine_id=draft.machine_id, outcome="committed", actions=actions,
                time_to_work_order_s=elapsed_s, language=lang, commit=False,
                confirmed_via=via, channel=channel,
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    delete_session(session_id)
    return result


# ----------------------------------------------------------------------------
# Learning loop
# ----------------------------------------------------------------------------
@log_gate_blocks
def submit_knowledge(machine_id: str, symptom: str, what_worked: str,
                     parts_used: str = "", author: str = "operator",
                     work_order_id: int | None = None) -> dict:
    if not what_worked.strip():
        raise GateRejection("empty_note", "Say what fixed the problem first.", 400)
    m = machine(machine_id)
    cur = conn.execute(
        "INSERT INTO knowledge (created_at, machine_id, machine_type, symptom, "
        "what_worked, parts_used, author, approved, plant_id, work_order_id, status) "
        "VALUES (?,?,?,?,?,?,?,0,?,?, 'pending')",
        (now(), machine_id, m["type"] if m else None, symptom, what_worked.strip()[:800],
         parts_used, author, settings.plant_id, work_order_id),
    )
    conn.commit()
    return {"action": "knowledge_pending", "knowledge_id": cur.lastrowid,
            "message": "Supervisor approval kaaga wait aagudhu."}


@log_gate_blocks
def approve_knowledge(knowledge_id: int) -> dict:
    row = conn.execute("SELECT * FROM knowledge WHERE id=?", (knowledge_id,)).fetchone()
    if not row:
        raise GateRejection("not_found", "knowledge not found", 404)
    conn.execute("UPDATE knowledge SET approved=1, status='approved' WHERE id=?",
                 (knowledge_id,))
    if row["work_order_id"]:
        conn.execute("UPDATE work_orders SET status='approved' WHERE id=? AND "
                     "status='resolved'", (row["work_order_id"],))
    conn.commit()
    retriever.reindex()
    return {"action": "knowledge_approved", "knowledge_id": knowledge_id,
            "message": "Knowledge base la join aayiduchu. Next shift ku useful."}


@log_gate_blocks
def reject_knowledge(knowledge_id: int, reason: str = "") -> dict:
    row = conn.execute("SELECT * FROM knowledge WHERE id=?", (knowledge_id,)).fetchone()
    if not row:
        raise GateRejection("not_found", "knowledge not found", 404)
    conn.execute("UPDATE knowledge SET approved=0, status='rejected' WHERE id=?",
                 (knowledge_id,))
    conn.commit()
    retriever.reindex()
    return {"action": "knowledge_rejected", "knowledge_id": knowledge_id,
            "reason": reason[:200]}


@log_gate_blocks
def close_work_order(wo_id: int, what_worked: str, *, parts_used: str = "",
                     author: str = "operator") -> dict:
    """Mark a work order resolved and queue what worked for approval."""
    row = conn.execute("SELECT * FROM work_orders WHERE id=? AND plant_id=?",
                       (wo_id, settings.plant_id)).fetchone()
    if not row:
        raise GateRejection("not_found", f"Work order {wo_id} not found.", 404)
    if row["status"] != "open":
        raise GateRejection("already_closed", f"Work order {wo_id} is already {row['status']}.")
    if not what_worked.strip():
        raise GateRejection("empty_note", "Say what fixed the problem first.", 400)
    resolved = now()
    with WRITE_LOCK:
        conn.execute(
            "UPDATE work_orders SET status='resolved', resolved_at=?, what_worked=? "
            "WHERE id=?", (resolved, what_worked.strip()[:800], wo_id))
        still_open = conn.execute(
            "SELECT 1 FROM work_orders WHERE machine_id=? AND status='open' AND plant_id=?",
            (row["machine_id"], settings.plant_id)).fetchone()
        if not still_open:
            conn.execute("UPDATE machines SET status='running', down_since=NULL "
                         "WHERE id=? AND plant_id=?", (row["machine_id"], settings.plant_id))
        conn.commit()
    note = submit_knowledge(row["machine_id"], row["symptom"], what_worked,
                            parts_used or row["part_sku"] or "", author, wo_id)
    event(event="close", machine_id=row["machine_id"], outcome="resolved",
          language=row["language"] if "language" in row.keys() else None)
    return {"action": "work_order_resolved", "work_order_id": wo_id,
            "resolved_at": resolved, "knowledge_id": note["knowledge_id"],
            "message": "Repair note supervisor approval ku pochu."}


# ----------------------------------------------------------------------------
# Lookups used by the voice agent
# ----------------------------------------------------------------------------
def resolve_machine(spoken_name: str) -> dict:
    intent = extract(spoken_name, confidence=1.0)
    if intent.machine_id and machine(intent.machine_id):
        m = machine(intent.machine_id)
        return {"status": "ok", "machine_id": m["id"], "machine_name": m["name"],
                "machine_status": m["status"]}
    candidates = candidate_machines(intent.machine_type)
    if candidates:
        names = [c["id"] for c in candidates[:2]]
        return {"status": "ambiguous", "candidates": candidates[:2],
                "question": " ah, ".join(names) + " ah?"}
    return {"status": "not_found", "question": "Enna machine sollunga? (eg CNC 3)"}


def machine_status(machine_id: str) -> dict:
    m = machine(machine_id)
    if not m:
        raise GateRejection("not_found", f"Unknown machine: {machine_id}", 404)
    jobs = db.rows_to_dicts(conn.execute(
        "SELECT id, priority, symptom, technician, created_at FROM work_orders "
        "WHERE machine_id=? AND status='open' AND plant_id=? ORDER BY id DESC",
        (machine_id, settings.plant_id)))
    state = "down" if m["status"] == "down" else ("open_job" if jobs else "running")
    return {"machine_id": m["id"], "name": m["name"], "line": m["line"],
            "state": state, "down_since": m["down_since"], "open_jobs": jobs}


def _words(text: str | None) -> set[str]:
    return {w for w in re.findall(r"[a-z]{3,}", (text or "").lower())}


def past_fixes(machine_id: str | None, text: str = "", symptoms: list[str] | None = None,
               limit: int = 3) -> list[dict]:
    """Earlier resolutions for this fault: same machine first, then same type.

    Ranks past tickets and resolved work orders by symptom overlap with the
    report, so the operator sees how this problem was fixed before.
    """
    m = machine(machine_id)
    if not m:
        return []
    want = _words(text) | {s.lower() for s in (symptoms or [])}
    rows = db.rows_to_dicts(conn.execute(
        "SELECT date, machine_id, symptom, fix, parts_used, technician, manual_page, "
        "'ticket' AS kind, id FROM tickets WHERE machine_type=? AND plant_id=?",
        (m["type"], settings.plant_id)))
    rows += db.rows_to_dicts(conn.execute(
        "SELECT resolved_at AS date, machine_id, symptom, what_worked AS fix, "
        "part_sku AS parts_used, technician, manual_page, 'work_order' AS kind, id "
        "FROM work_orders WHERE machine_id LIKE ? AND resolved_at IS NOT NULL "
        "AND what_worked IS NOT NULL AND plant_id=?",
        (f"{m['type']}-%", settings.plant_id)))
    scored = []
    for r in rows:
        overlap = len(want & _words(r["symptom"]))
        if overlap == 0:
            continue
        same = r["machine_id"] == m["id"]
        scored.append((same, overlap, r["date"] or "", r))
    scored.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    out = []
    for same, _overlap, _d, r in scored[:limit]:
        out.append({
            "date": (r["date"] or "")[:10], "machine_id": r["machine_id"], "same_machine": same,
            "symptom": r["symptom"], "fix": r["fix"], "parts": r["parts_used"] or "",
            "technician": r["technician"] or "", "manual_page": r["manual_page"],
            "source": f"Ticket {(r['date'] or '')[:10]}" if r["kind"] == "ticket"
            else f"WO #{r['id']}",
        })
    return out


def manual_for(machine_id: str | None, text: str = "",
               symptoms: list[str] | None = None) -> dict | None:
    """The maker-manual page and previous fixes for a fault. Never raises."""
    if symptoms is None:
        # Same multilingual synonym buckets as diagnosis (satham -> sound, ...).
        symptoms = extract(text, 1.0).symptoms if text else []
    try:
        found = manuals.lookup(machine_id, text, symptoms)
    except Exception:
        found = None
    try:
        fixes = past_fixes(machine_id, text, symptoms)
    except Exception:
        fixes = []
    if not found and not fixes:
        return None
    return {**(found or {"machine_id": machine_id}), "past_fixes": fixes}


TECH_FOR_TYPE = {"CNC": "Murugan", "PUMP": "Saravanan", "LOOM": "Lakshmi"}


def manual_match(intent, transcript: str):
    """(Match, manual payload) when a curated maker-manual guide covers the fault.

    Only curated guides count (not the fuzzy page search), and the guide must
    share a canonical symptom with the report, so off-topic talk still refuses.
    """
    if not intent.machine_id or not intent.symptoms:
        return None
    found = manual_for(intent.machine_id, transcript, intent.symptoms)
    g = (found or {}).get("guide") or {}
    curated = manuals.guide(g.get("id"))
    if not curated or not set(curated.get("answers", [])) & set(intent.symptoms):
        return None
    doc = manuals.document(curated["doc"])
    steps = "; ".join(s["text"] for s in found["steps"])
    source = f"{doc['publisher'].split(' (')[0]} {doc['title']} page {g['label']}"
    label = int(g["label"]) if str(g["label"]).isdigit() else None
    match = Match(score=1.0, doc=Doc(
        kind="maker_manual", source=source, text=steps, machine_id=intent.machine_id,
        machine_type=intent.machine_type, fix=f"{g['title']}: {steps}", part_sku="",
        manual_page=label, technician=TECH_FOR_TYPE.get(intent.machine_type or "")))
    return match, found


def search_text(transcript: str, symptoms: list[str]) -> str:
    """Live speech often arrives in Tamil/Devanagari/... script while tickets and
    manuals are in English. For mostly non-Latin reports, add the English words of
    the symptoms the rules found, so "ஹீட் அதிகமா இருக்கு" also searches "overheating heat"."""
    letters = [ch for ch in transcript if ch.isalpha()]
    native = sum(1 for ch in letters if ord(ch) > 0x2FF)
    if not symptoms or not letters or native / len(letters) < 0.3:
        return transcript
    extra = " ".join(SEARCH_WORDS[s] for s in symptoms if s in SEARCH_WORDS)
    return f"{transcript} {extra}"


def machine_roster() -> str:
    """One line per machine for the voice prompt, so the agent never invents one."""
    lines = []
    for m in db.rows_to_dicts(conn.execute(
            "SELECT id, name, line FROM machines WHERE plant_id=? ORDER BY id",
            (settings.plant_id,))):
        entry = manuals.machine_entry(m["id"]) or {}
        model = f", {entry['model']}" if entry.get("model") else ""
        lines.append(f"- {m['id']}: {m['name']}{model}, line {m['line']}")
    return "\n".join(lines)


def machine_brief(machine_id: str | None) -> str:
    """A short spoken-context summary of one machine (QR calls start with this)."""
    m = machine(machine_id)
    if not m:
        return ""
    entry = manuals.machine_entry(m["id"]) or {}
    status = machine_status(m["id"])
    jobs = status["open_jobs"]
    state = ("down" if status["state"] == "down"
             else f"open job #{jobs[0]['id']} with {jobs[0]['technician']}" if jobs else "running")
    last = service_history(m["id"], 1)["history"]
    last_txt = f"; last repair {last[0]['date'][:10]}: {last[0]['fix']}" if last else ""
    model = f", {entry['model']}" if entry.get("model") else ""
    return f"{m['id']} ({m['name']}{model}, line {m['line']}): {state}{last_txt}"


def service_history(machine_id: str, limit: int = 3) -> dict:
    if not machine(machine_id):
        raise GateRejection("not_found", f"Unknown machine: {machine_id}", 404)
    limit = max(1, min(int(limit or 3), 8))
    rows = db.rows_to_dicts(conn.execute(
        "SELECT date, symptom, fix, technician FROM tickets WHERE machine_id=? "
        "AND plant_id=? ORDER BY date DESC LIMIT ?", (machine_id, settings.plant_id, limit)))
    done = db.rows_to_dicts(conn.execute(
        "SELECT resolved_at AS date, symptom, what_worked AS fix, technician "
        "FROM work_orders WHERE machine_id=? AND resolved_at IS NOT NULL AND plant_id=? "
        "ORDER BY resolved_at DESC LIMIT ?", (machine_id, settings.plant_id, limit)))
    history = sorted(rows + done, key=lambda r: r["date"] or "", reverse=True)[:limit]
    return {"machine_id": machine_id, "history": history}
