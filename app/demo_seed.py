"""Deterministic demo history for judging.

Fills the *history* tables (events, transcripts, work orders, escalations,
knowledge gaps, pending knowledge, WhatsApp log) with ~120 plausible sessions
over 30 days so KPIs, trends and the console have real rows to read. The same
`seed` and `now` always produce the same rows.

It never touches fixtures or the retrieval corpus (machines, parts, tickets,
manual_excerpts, chats, technicians, approved knowledge, ingested_chunks), so
eval results are identical to a fresh database. Machine status and open jobs
are derived by the API from these work orders.

Everything inserted here is synthetic and flagged by app_meta demo_data=1.

    python -m app.demo_seed --db var/demo.db
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from . import db
from .settings import settings

DEFAULT_SEED = 20261212
N_SESSIONS = 120
OUTCOMES = {"commit": 62, "escalate": 20, "refusal": 10, "clarify": 28}
N_OPEN = 4
N_HAZARD_ESCALATIONS = 5
N_PENDING_KNOWLEDGE = 5
N_GAPS = 7
GATE_CODES = ["operator_did_not_agree", "readback_not_spoken", "no_operator_reply",
              "stale_confirmation", "hazard_active", "draft_mismatch",
              "readback_required", "no_operator_words"]
HISTORY_TABLES = ("call_events", "call_transcripts", "work_orders", "escalations",
                  "knowledge_gaps", "whatsapp_log", "commits", "sessions", "app_meta")
LANG_WEIGHTS = {"ta": 35, "hi": 20, "en": 20, "te": 10, "kn": 8, "ml": 7}

# type -> faults. (symptom tokens, ticket source, manual page, part, technician, fix)
FAULTS: dict[str, list[tuple]] = {
    "CNC": [
        ("spindle vibration, coolant leak", "Past ticket 2026-03-12 (CNC-3)", 41, "BRG-6205",
         "Murugan", "Replaced spindle bearing 6205 and coolant pump seal; vibration cleared."),
        ("spindle vibration", "Past ticket 2026-08-09 (CNC-2)", 42, "BRG-6205", "Murugan",
         "Replaced spindle bearing 6205, re-torqued lock nut."),
        ("spindle overheating, coolant not flowing", "Past ticket 2026-04-02 (CNC-8)", 18,
         "SEAL-CP12", "Murugan", "Cleared coolant line, replaced pump seal."),
        ("coolant leak", "Past ticket 2026-07-22 (CNC-5)", 18, "", "Murugan",
         "Tightened manifold union fittings, no parts needed."),
        ("control panel fuse blown", "Past ticket 2026-09-10 (CNC-6)", 5, "FUSE-16A", "Arun",
         "Replaced 16A control fuse, checked wiring."),
    ],
    "PUMP": [
        ("coolant leak", "Past ticket 2026-05-15 (PUMP-1)", 7, "SEAL-CP12", "Saravanan",
         "Replaced coolant pump seal SEAL-CP12."),
        ("hydraulic oil leak", "Past ticket 2026-06-01 (PUMP-2)", 23, "SEAL-HY9", "Saravanan",
         "Isolated machine, replaced hydraulic oil seal."),
        ("low coolant pressure", "Past ticket 2026-10-01 (PUMP-1)", 7, "SEAL-CP12", "Saravanan",
         "Cleaned impeller, replaced coolant pump seal."),
    ],
    "LOOM": [
        ("shuttle jam, thread break", "Past ticket 2026-06-18 (LOOM-1)", 12, "SHUT-LM3",
         "Lakshmi", "Replaced loom shuttle, adjusted warp tension."),
        ("belt slipping", "Past ticket 2026-07-04 (LOOM-2)", 30, "BELT-V40", "Lakshmi",
         "Replaced V-belt A40 and re-tensioned."),
        ("thread break", "Past ticket 2026-08-28 (LOOM-1)", 12, "SHUT-LM3", "Lakshmi",
         "Replaced shuttle."),
    ],
}
MACHINE_WEIGHTS = {"CNC-3": 4, "CNC-8": 3, "CNC-4": 2, "CNC-6": 2, "PUMP-1": 3, "LOOM-1": 3}

SAY = {  # operator phrasing per language; {m} machine, {f} fault
    "ta": "{m} la {f} varudhu, konjam paarunga",
    "hi": "{m} mein {f} ho raha hai, dekhiye",
    "en": "{m} has {f}, please help",
    "te": "{m} lo {f} vastondi, chudandi",
    "kn": "{m} alli {f} aagide, nodi",
    "ml": "{m} il {f} und, onnu nokku",
}
HAZARD_SAY = {
    "ta": "{m} la smoke varudhu, spark um adikkudhu",
    "hi": "{m} se dhuan aur chingari nikal rahi hai",
    "en": "smoke and sparks from the {m} panel",
    "te": "{m} lo smoke vastondi, spark kuda vastondi",
    "kn": "{m} alli hogu mattu spark baruttide",
    "ml": "{m} il ninnu pukayum spark um varunnu",
}
UNKNOWN_FAULTS = ["green algae in coolant tank", "paint peeling off housing",
                  "unusual clicking after power cut", "display flickers at night",
                  "oil smell near gearbox cover", "new rattle only on cold start",
                  "label missing on control box"]
BLOCK_SAY = {
    "operator_did_not_agree": "nahi, wait, wrong machine",
    "readback_not_spoken": "",
    "no_operator_reply": "",
    "stale_confirmation": "haan confirm",
    "draft_mismatch": "haan, but make it low priority",
    "readback_required": "confirm panna",
    "no_operator_words": "",
}


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _pick(rng: random.Random, weights: dict) -> str:
    keys = sorted(weights)
    return rng.choices(keys, weights=[weights[k] for k in keys])[0]


def _spoken(machine_id: str) -> str:
    return machine_id.replace("-", " ").title().replace("Cnc", "CNC")


def _reset(conn: sqlite3.Connection) -> None:
    for table in HISTORY_TABLES:
        conn.execute(f"DELETE FROM {table}")
    # Fixtures start with no knowledge rows; keep anything already approved.
    conn.execute("DELETE FROM knowledge WHERE approved=0")


def _day_weights(n_days: int) -> list[float]:
    return [3.0 if back < 14 else 1.0 for back in range(n_days)]


def _plan_sessions(rng: random.Random, now: datetime, machines: list[sqlite3.Row]) -> list[dict]:
    outcomes = [o for o, n in OUTCOMES.items() for _ in range(n)]
    assert len(outcomes) == N_SESSIONS
    rng.shuffle(outcomes)

    n_days = 30
    backs = list(range(n_days))  # one session on every day first
    backs += rng.choices(range(n_days), weights=_day_weights(n_days), k=N_SESSIONS - n_days)
    rng.shuffle(backs)

    ids = [m["id"] for m in machines]
    weights = [MACHINE_WEIGHTS.get(i, 1) for i in ids]
    plans = []
    for i in range(N_SESSIONS):
        day = (now - timedelta(days=backs[i])).replace(hour=0, minute=0, second=0, microsecond=0)
        start = day + timedelta(minutes=rng.randint(6 * 60, 22 * 60), seconds=rng.randint(0, 59))
        start = min(start, now - timedelta(minutes=rng.randint(25, 90)))
        mid = rng.choices(ids, weights=weights)[0]
        plans.append({
            "i": i, "outcome": outcomes[i], "start": start, "machine_id": mid,
            "language": _pick(rng, LANG_WEIGHTS),
            "session_id": "demo-" + "".join(rng.choices("0123456789abcdef", k=8)),
            "fault": rng.choice(FAULTS[mid.split("-")[0]]),
            "priority": rng.choices(["high", "medium", "low"], weights=[50, 35, 15])[0],
        })
    plans.sort(key=lambda p: (p["start"], p["i"]))
    # every language appears at least once
    for code, plan in zip(LANG_WEIGHTS, plans[:: max(1, len(plans) // len(LANG_WEIGHTS))], strict=False):
        plan["language"] = code

    commits = [p for p in plans if p["outcome"] == "commit"]
    rng.shuffle(commits)
    n_voice = round(0.75 * len(commits))
    for k, p in enumerate(commits):
        p["via"] = "voice" if k < n_voice else "button"
    for p in plans:
        if p["outcome"] == "commit":
            p["channel"] = "live" if p["via"] == "voice" else "http"
        else:
            p["channel"] = "live" if rng.random() < 0.7 else "http"
    return plans


def seed(conn: sqlite3.Connection, *, now: datetime | None = None,
         seed: int = DEFAULT_SEED) -> dict:
    """Reset history and app_meta, then write the deterministic demo history."""
    now = (now or datetime.now()).replace(microsecond=0)
    rng = random.Random(seed)
    pid = settings.plant_id
    machines = conn.execute("SELECT * FROM machines WHERE plant_id=? ORDER BY id", (pid,)).fetchall()
    if not machines:
        raise RuntimeError("fixtures are not seeded: call db.init_db first")
    techs = {r["name"]: r["whatsapp"] for r in conn.execute(
        "SELECT name, whatsapp FROM technicians WHERE plant_id=?", (pid,))}

    conn.execute("BEGIN IMMEDIATE")
    try:
        _reset(conn)
        plans = _plan_sessions(rng, now, machines)
        events: list[tuple] = []  # (created_at, seq, kwargs)
        lines: list[tuple] = []   # (created_at, seq, session_id, role, text)

        def ev(at: datetime, session: dict | None, event: str, **kw) -> None:
            events.append((_iso(at), len(events), dict(
                event=event, session_id=session["session_id"] if session else None,
                machine_id=kw.pop("machine_id", session["machine_id"] if session else None),
                language=kw.pop("language", session["language"] if session else None),
                channel=kw.pop("channel", session["channel"] if session else None), **kw)))

        def say(at: datetime, session: dict, role: str, text: str) -> None:
            lines.append((_iso(at), len(lines), session["session_id"], role, text))

        def sources_for(p: dict) -> list[dict]:
            symptom, source, page, sku, _tech, fix = p["fault"]
            return [{"kind": "ticket", "source": source, "score": round(rng.uniform(.78, .97), 3),
                     "fix": fix, "manual_page": page}]

        def wa(at: datetime, to: str, name: str, body: str) -> int:
            cur = conn.execute(
                'INSERT INTO whatsapp_log (created_at, "to", recipient_name, body, mode, plant_id) '
                "VALUES (?,?,?,?,?,?)", (_iso(at), to, name, body, "mock", pid))
            return cur.lastrowid

        def llm_cost() -> tuple[int, int, float | None]:
            tin, tout = rng.randint(380, 1500), rng.randint(40, 260)
            cost = round(rng.uniform(0.15, 0.65), 2) if rng.random() < 0.6 else None
            return tin, tout, cost

        wo_rows: list[dict] = []
        gaps = 0
        refusal_plans = [p for p in plans if p["outcome"] == "refusal"]
        gap_sessions = {p["session_id"] for p in refusal_plans[:N_GAPS]}
        hazard_plans = [p for p in plans if p["outcome"] == "escalate"][:N_HAZARD_ESCALATIONS]
        hazard_ids = {p["session_id"] for p in hazard_plans}

        for p in plans:
            t0, m, lang = p["start"], p["machine_id"], p["language"]
            spoken = _spoken(m)
            symptom, source, page, sku, tech, fix = p["fault"]
            phrase = SAY[lang].format(m=spoken, f=symptom.split(",")[0])
            ev(t0, p, "call_started", outcome="started")
            say(t0, p, "agent", "Vanakkam, ShopFloor Voice here. Enna prachanai?")
            t = t0 + timedelta(seconds=rng.randint(4, 12))
            if p["channel"] == "live":
                ev(t, p, "first_audio", latency_ms=rng.randint(380, 1350))
            say(t, p, "user", phrase)
            t += timedelta(seconds=rng.randint(2, 6))

            if p["outcome"] == "commit":
                tin, tout, cost = llm_cost()
                ev(t, p, "diagnose", outcome="drafted", retrieval_status="ok",
                   latency_ms=rng.randint(650, 2300), tokens_in=tin, tokens_out=tout,
                   cost_inr=cost, transcript=phrase, sources=sources_for(p))
                say(t + timedelta(seconds=2), p, "agent",
                    f"{fix} (Source: {source}). Work order create pannalaama?")
                say(t + timedelta(seconds=19), p, "user", "haan, confirm")
                t += timedelta(seconds=rng.randint(25, 120))
                p["commit_at"] = t
                wo_rows.append({"plan": p, "created": t})
                say(t, p, "agent", "Work order create pannachu. Technician ku message anuppiduchu.")
            elif p["outcome"] == "escalate":
                hazard = p["session_id"] in hazard_ids
                words = HAZARD_SAY[lang].format(m=spoken) if hazard else phrase
                reasons = (["Hazard reported: smoke, spark"] if hazard
                           else [f"{m} down {rng.randint(130, 900)} min (limit 120 min)"])
                p["esc_at"] = t
                p["esc_reasons"] = "; ".join(reasons)
                p["esc_words"] = words
                p["hazard"] = hazard
                say(t - timedelta(seconds=2), p, "user", words)
                ev(t, p, "escalate", outcome="escalated", hazard=hazard, transcript=words,
                   latency_ms=rng.randint(220, 700))
                say(t + timedelta(seconds=2), p, "agent",
                    "Idhu safety issue. Supervisor ku flag panren. A human supervisor has been alerted.")
            elif p["outcome"] == "refusal":
                unknown = rng.choice(UNKNOWN_FAULTS)
                words = SAY[lang].format(m=spoken, f=unknown)
                tin, tout, cost = llm_cost()
                ev(t, p, "refusal", outcome="no_verified_fix", retrieval_status="no_verified_fix",
                   latency_ms=rng.randint(500, 1600), tokens_in=tin, tokens_out=tout,
                   cost_inr=cost, transcript=words)
                say(t - timedelta(seconds=1), p, "user", words)
                say(t + timedelta(seconds=2), p, "agent",
                    "Sorry, verified fix kidaikala. Naan guess panna maatten. Supervisor ah koopdunga.")
                if p["session_id"] in gap_sessions:
                    gaps += 1
                    conn.execute(
                        "INSERT INTO knowledge_gaps (plant_id, created_at, machine_id, query, "
                        "best_score, session_id, resolved) VALUES (?,?,?,?,?,?,?)",
                        (pid, _iso(t), m, words, round(rng.uniform(0.31, 0.62), 3),
                         p["session_id"], 1 if gaps in (1, 2) else 0))
            else:  # clarify
                ev(t, p, "clarify", outcome="clarified", latency_ms=rng.randint(450, 1200),
                   transcript=phrase)
                say(t + timedelta(seconds=2), p, "agent", "Enna machine? CNC 3 ah, CNC 4 ah?")
            p["last_at"] = t

        # ----- work orders -------------------------------------------------
        # Open jobs are the newest few, one per machine; everything older was
        # closed within hours, as on a real floor.
        open_idx: set[int] = set()
        seen: set[str] = set()
        for k in sorted(range(len(wo_rows)), key=lambda k: wo_rows[k]["created"], reverse=True):
            mid = wo_rows[k]["plan"]["machine_id"]
            if mid not in seen:
                open_idx.add(k)
                seen.add(mid)
            if len(open_idx) == N_OPEN:
                break
        resolved_idx = set(range(len(wo_rows))) - open_idx

        for k, w in enumerate(wo_rows):
            p = w["plan"]
            symptom, source, page, sku, tech, fix = p["fault"]
            created = w["created"]
            resolved_at = what = None
            status = "open"
            if k in resolved_idx:
                minutes = (rng.randint(25, 150) if rng.random() < 0.85
                           else rng.randint(180, 420))
                resolved_dt = created + timedelta(minutes=minutes)
                if resolved_dt > now - timedelta(minutes=5):
                    resolved_dt = created + (now - created) * 0.6
                resolved_at, what, status = _iso(resolved_dt), fix, "resolved"
            cur = conn.execute(
                "INSERT INTO work_orders (created_at, machine_id, symptom, priority, technician, "
                "part_sku, manual_page, status, plant_id, resolved_at, what_worked, language, "
                "escalated, source, session_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,0,?,?)",
                (_iso(created), p["machine_id"], symptom, p["priority"], tech, sku or None,
                 page, status, pid, resolved_at, what, p["language"], source, p["session_id"]))
            w.update(id=cur.lastrowid, resolved_at=resolved_at, status=status)
            wa(created + timedelta(seconds=3), techs.get(tech, "+91900000000"), tech,
               f"WO#{cur.lastrowid} {p['machine_id']}: {symptom} [{p['priority']}]. "
               f"Fix: {fix} (ref {source}).")
            ev(created, p, "commit", outcome="committed", confirmed_via=p["via"],
               time_to_work_order_s=float(rng.randint(40, 190)),
               actions=[{"step": "work_order", "status": "done",
                         "label": f"Work order #{cur.lastrowid} created"},
                        {"step": "notification", "status": "done",
                         "label": f"Message sent to {tech} (mock)"}])
            if resolved_at:
                ev(datetime.fromisoformat(resolved_at), None, "close", outcome="resolved",
                   machine_id=p["machine_id"], language=p["language"], channel=None)

        # ----- pending knowledge on the newest resolved orders ---------------
        newest = sorted((w for w in wo_rows if w["status"] == "resolved"),
                        key=lambda w: w["resolved_at"], reverse=True)[:N_PENDING_KNOWLEDGE]
        for w in newest:
            p = w["plan"]
            symptom, source, page, sku, tech, fix = p["fault"]
            conn.execute(
                "INSERT INTO knowledge (created_at, machine_id, machine_type, symptom, what_worked, "
                "parts_used, author, approved, plant_id, work_order_id, status) "
                "VALUES (?,?,?,?,?,?,?,0,?,?, 'pending')",
                (w["resolved_at"], p["machine_id"], p["machine_id"].split("-")[0], symptom,
                 fix, sku, tech, pid, w["id"]))

        # ----- escalations, all acknowledged --------------------------------
        for p in (q for q in plans if q["outcome"] == "escalate"):
            at = p["esc_at"]
            wa_id = wa(at + timedelta(seconds=2), "+91900000000", "Duty Supervisor",
                       f"SAFETY ESCALATION [{'critical' if p['hazard'] else 'high'}] "
                       f"{p['machine_id']}: {p['esc_reasons']}. Operator said: {p['esc_words'][:120]}")
            ack = at + timedelta(seconds=int(rng.uniform(1.0, 6.0) * 60))
            conn.execute(
                "INSERT INTO escalations (created_at, session_id, machine_id, reasons, transcript, "
                "supervisor_message_id, status, plant_id, acknowledged_at, severity) "
                "VALUES (?,?,?,?,?,?,'acknowledged',?,?,?)",
                (_iso(at), p["session_id"], p["machine_id"], p["esc_reasons"], p["esc_words"][:500],
                 wa_id, pid, _iso(ack), "critical" if p["hazard"] else "high"))

        # ----- gate blocks: 18 refused writes across all eight codes -----------
        codes = (GATE_CODES * 2 + ["operator_did_not_agree", "readback_not_spoken"])[:18]
        hazard_pool = [q for q in plans if q["session_id"] in hazard_ids]
        commit_pool = [q for q in plans if q["outcome"] == "commit"]
        rng.shuffle(commit_pool)
        for code in codes:
            p = hazard_pool.pop(0) if code == "hazard_active" else commit_pool.pop()
            base = p["esc_at"] if code == "hazard_active" else p["start"] + timedelta(seconds=40)
            at = base + timedelta(seconds=rng.randint(15, 60))
            words = (HAZARD_SAY[p["language"]].format(m=_spoken(p["machine_id"]))
                     if code == "hazard_active" else BLOCK_SAY[code])
            ev(at, p, "gate_block", outcome=code, hazard=(code == "hazard_active"),
               transcript=words)

        # ----- persist events and transcripts in time order ------------------
        for created_at, _seq, kw in sorted(events, key=lambda e: (e[0], e[1])):
            sources = kw.pop("sources", None)
            actions = kw.pop("actions", None)
            hazard = bool(kw.pop("hazard", False))
            transcript = kw.pop("transcript", "")
            conn.execute(
                "INSERT INTO call_events (plant_id, session_id, created_at, event, machine_id, "
                "outcome, retrieval_status, latency_ms, tokens_in, tokens_out, cost_inr, hazard, "
                "transcript, sources_json, actions_json, time_to_work_order_s, language, channel, "
                "confirmed_via) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, kw["session_id"], created_at, kw["event"], kw["machine_id"],
                 kw.get("outcome"), kw.get("retrieval_status"), kw.get("latency_ms"),
                 kw.get("tokens_in", 0), kw.get("tokens_out", 0), kw.get("cost_inr"),
                 int(hazard), transcript[:1000], json.dumps(sources or []),
                 json.dumps(actions or []), kw.get("time_to_work_order_s"), kw["language"],
                 kw["channel"], kw.get("confirmed_via")))
        for created_at, _seq, sid, role, text in sorted(lines, key=lambda e: (e[0], e[1])):
            conn.execute(
                "INSERT INTO call_transcripts (plant_id, session_id, created_at, role, text) "
                "VALUES (?,?,?,?,?)", (pid, sid, created_at, role, text))

        for key, value in (("demo_data", "1"), ("demo_generated_at", _iso(now)),
                           ("demo_seed", str(seed))):
            conn.execute("INSERT INTO app_meta (key, value, updated_at) VALUES (?,?,?)",
                         (key, value, _iso(now)))
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    def n(sql: str) -> int:
        return conn.execute(sql).fetchone()[0]

    return {
        "sessions": n("SELECT COUNT(DISTINCT session_id) FROM call_events WHERE event='call_started'"),
        "commits": n("SELECT COUNT(*) FROM call_events WHERE event='commit'"),
        "escalations": n("SELECT COUNT(*) FROM escalations"),
        "refusals": n("SELECT COUNT(*) FROM call_events WHERE event='refusal'"),
        "clarifies": n("SELECT COUNT(*) FROM call_events WHERE event='clarify'"),
        "work_orders": n("SELECT COUNT(*) FROM work_orders"),
        "resolved": n("SELECT COUNT(*) FROM work_orders WHERE status='resolved'"),
        "open": n("SELECT COUNT(*) FROM work_orders WHERE status='open'"),
        "gate_blocks": n("SELECT COUNT(*) FROM call_events WHERE event='gate_block'"),
        "hazard_events": n("SELECT COUNT(*) FROM call_events WHERE hazard=1"),
        "knowledge_gaps": n("SELECT COUNT(*) FROM knowledge_gaps"),
        "pending_knowledge": n("SELECT COUNT(*) FROM knowledge WHERE approved=0 AND status='pending'"),
        "whatsapp": n("SELECT COUNT(*) FROM whatsapp_log"),
        "events": n("SELECT COUNT(*) FROM call_events"),
        "transcripts": n("SELECT COUNT(*) FROM call_transcripts"),
        "seed": seed,
        "generated_at": _iso(now),
    }


def seed_database(path: str | Path, *, now: datetime | None = None,
                  seed_value: int = DEFAULT_SEED) -> dict:
    """Create a fresh database file with fixtures plus demo history."""
    path = Path(path)
    for suffix in ("", "-wal", "-shm"):
        try:
            Path(str(path) + suffix).unlink()
        except FileNotFoundError:
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = db.connect(path)
    try:
        db.init_db(conn)
        summary = seed(conn, now=now, seed=seed_value)
    finally:
        conn.close()
    summary["db"] = str(path)
    return summary


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Create a deterministic demo database.")
    parser.add_argument("--db", default="var/demo.db", help="database file to (re)create")
    parser.add_argument("--now", default=None, help="ISO timestamp to treat as 'now'")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--if-missing", action="store_true",
                        help="only build the database when the file does not exist yet")
    args = parser.parse_args(argv)
    if args.if_missing and Path(args.db).exists():
        print(json.dumps({"db": args.db, "skipped": "already exists"}))
        return
    now = datetime.fromisoformat(args.now) if args.now else None
    print(json.dumps(seed_database(args.db, now=now, seed_value=args.seed), indent=2))


if __name__ == "__main__":
    main()
