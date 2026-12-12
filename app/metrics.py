"""Metrics computed from real call events and work orders, never typed into a slide.

KPIs follow the problem statement's success measures:
  * mean time to repair (created -> resolved)
  * downtime minutes per line this month
  * share of faults resolved at the machine without escalation
  * share of work orders that cite a manual page / ticket / chat
  * repeat-fault rate (same machine + overlapping symptom within 30 days)
  * voice sessions per shift (8-hour shifts)
"""
from __future__ import annotations

import json
import math
import sqlite3
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from .settings import settings

REPEAT_WINDOW_DAYS = 30
REORDER_LEAD_DAYS = 7  # typical local supplier lead time for these spares


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


def estimate_cost_inr(tokens_in: int, tokens_out: int) -> float:
    return round(
        tokens_in / 1_000_000 * settings.cost_inr_per_million_in
        + tokens_out / 1_000_000 * settings.cost_inr_per_million_out,
        4,
    )


def record_event(conn: sqlite3.Connection, *, event: str, session_id: str | None = None,
                 machine_id: str | None = None, outcome: str | None = None,
                 retrieval_status: str | None = None, latency_ms: int | None = None,
                 tokens_in: int = 0, tokens_out: int = 0, hazard: bool = False,
                 transcript: str = "", sources: list | None = None,
                 actions: list | None = None,
                 time_to_work_order_s: float | None = None,
                 language: str | None = None, channel: str | None = None,
                 commit: bool = True, created_at: str | None = None,
                 cost_inr: float | None = None,
                 confirmed_via: str | None = None) -> None:
    if cost_inr is not None:
        cost = cost_inr
    else:
        cost = estimate_cost_inr(tokens_in, tokens_out) if (
            tokens_in or tokens_out or settings.cost_inr_per_million_in
            or settings.cost_inr_per_million_out
        ) else None
    conn.execute(
        "INSERT INTO call_events (plant_id, session_id, created_at, event, "
        "machine_id, outcome, retrieval_status, latency_ms, tokens_in, "
        "tokens_out, cost_inr, hazard, transcript, sources_json, actions_json, "
        "time_to_work_order_s, language, channel, confirmed_via) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (settings.plant_id, session_id,
         created_at or datetime.now().isoformat(timespec="seconds"),
         event, machine_id, outcome, retrieval_status, latency_ms, tokens_in,
         tokens_out, cost, int(hazard), transcript[:1000],
         json.dumps(sources or []), json.dumps(actions or []),
         time_to_work_order_s, language, channel, confirmed_via),
    )
    if commit:
        conn.commit()


def _events(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM call_events WHERE plant_id=? ORDER BY id", (settings.plant_id,))]


def summary(conn: sqlite3.Connection) -> dict:
    rows = _events(conn)
    sessions = {r["session_id"] for r in rows if r["session_id"]}
    commits = {r["session_id"] for r in rows if r["event"] == "commit" and r["session_id"]}
    replies = [r["latency_ms"] for r in rows
               if r["event"] in ("diagnose", "refusal", "clarify")
               and r["latency_ms"] is not None]
    to_wo = [r["time_to_work_order_s"] for r in rows
             if r["event"] == "commit" and r["time_to_work_order_s"] is not None]
    retrieval = [r for r in rows if r["event"] in ("diagnose", "refusal")]
    refused = [r for r in retrieval if r["retrieval_status"] == "no_verified_fix"]
    costs = [r["cost_inr"] for r in rows if r["cost_inr"] is not None]
    return {
        "plant_id": settings.plant_id,
        "sessions": len(sessions),
        "work_orders_filed": len(commits),
        "completion_rate": round(len(commits) / len(sessions), 3) if sessions else None,
        "time_to_reply_p50_ms": percentile(replies, 50),
        "time_to_reply_p95_ms": percentile(replies, 95),
        "reply_samples": len(replies),
        "time_to_work_order_p50_s": percentile(to_wo, 50),
        "time_to_work_order_p95_s": percentile(to_wo, 95),
        "retrieval_attempts": len(retrieval),
        "refusals": len(refused),
        "refusal_rate": round(len(refused) / len(retrieval), 3) if retrieval else None,
        "source_hit_rate": (
            round((len(retrieval) - len(refused)) / len(retrieval), 3)
            if retrieval else None
        ),
        "escalations": sum(1 for r in rows if r["event"] == "escalate"),
        "hazard_events": sum(1 for r in rows if r["hazard"]),
        "avg_cost_inr": round(sum(costs) / len(costs), 4) if costs else None,
        "cost_configured": bool(settings.cost_inr_per_million_in
                                or settings.cost_inr_per_million_out),
        "cost_formula": (
            "tokens_in/1M × COST_INR_PER_MILLION_TOKENS_IN + "
            "tokens_out/1M × COST_INR_PER_MILLION_TOKENS_OUT"
        ),
        "recent": [
            {"created_at": r["created_at"], "event": r["event"],
             "machine_id": r["machine_id"], "outcome": r["outcome"],
             "retrieval_status": r["retrieval_status"],
             "latency_ms": r["latency_ms"]}
            for r in rows[-20:]
        ],
    }


# ---------------------------------------------------------------------------
# Brief KPIs
# ---------------------------------------------------------------------------
def _dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _symptom_tokens(symptom: str | None) -> set[str]:
    return {s.strip().lower() for s in (symptom or "").split(",") if s.strip()}


def _repeat_ids(ordered: list[dict], window_days: int) -> set[int]:
    """Indexes (into `ordered`) of orders preceded by a same-machine,
    overlapping-symptom order within `window_days`."""
    out: set[int] = set()
    for i, wo in enumerate(ordered):
        created = _dt(wo["created_at"])
        tokens = _symptom_tokens(wo.get("symptom"))
        for prev in ordered[:i]:
            if prev["machine_id"] != wo["machine_id"]:
                continue
            delta = created - _dt(prev["created_at"])
            if delta <= timedelta(days=window_days) and tokens & _symptom_tokens(prev.get("symptom")):
                out.add(i)
                break
    return out


def repeat_fault_rate(work_orders: list[dict], window_days: int = REPEAT_WINDOW_DAYS) -> float | None:
    """Share of work orders preceded by one on the same machine with an
    overlapping symptom within `window_days`."""
    ordered = sorted((w for w in work_orders if _dt(w.get("created_at"))),
                     key=lambda w: w["created_at"])
    if not ordered:
        return None
    return round(len(_repeat_ids(ordered, window_days)) / len(ordered), 3)


def _days(now: datetime, count: int = 14) -> list[str]:
    return [(now - timedelta(days=b)).date().isoformat() for b in range(count - 1, -1, -1)]


def _is_resolved(w: dict) -> bool:
    return bool(w.get("resolved_at")) or w.get("status") in ("resolved", "approved")


def _by_machine(conn, wos: list[dict], now: datetime) -> dict:
    cutoff = now - timedelta(days=30)
    days = _days(now)
    tickets = [dict(r) for r in conn.execute(
        "SELECT * FROM tickets WHERE plant_id=?", (settings.plant_id,))]
    out: dict[str, dict] = {}
    for m in conn.execute("SELECT * FROM machines WHERE plant_id=? ORDER BY id",
                          (settings.plant_id,)):
        mine = sorted((w for w in wos if w["machine_id"] == m["id"] and _dt(w.get("created_at"))),
                      key=lambda w: w["created_at"])
        recent = [w for w in mine if _dt(w["created_at"]) >= cutoff]
        repairs = []
        for w in recent:
            c, r = _dt(w["created_at"]), _dt(w.get("resolved_at"))
            if c and r and r >= c:
                repairs.append((r - c).total_seconds() / 60)
        flagged = _repeat_ids(mine, REPEAT_WINDOW_DAYS)
        repeats = sum(1 for i in flagged if _dt(mine[i]["created_at"]) >= cutoff)
        fixes = [(w["resolved_at"], w["what_worked"]) for w in mine
                 if w.get("resolved_at") and w.get("what_worked")]
        fixes += [(t["date"], t["fix"]) for t in tickets
                  if t["machine_id"] == m["id"] and t.get("fix")]
        last = max(fixes, key=lambda f: str(f[0])) if fixes else (None, None)
        out[m["id"]] = {
            "name": m["name"], "line": m["line"],
            "work_orders_30d": len(recent),
            "mttr_minutes": round(sum(repairs) / len(repairs), 1) if repairs else None,
            "repeats": repeats,
            "last_fix": last[1], "last_date": str(last[0])[:10] if last[0] else None,
            "open_jobs": sum(1 for w in mine if w.get("status") == "open"),
            "spark": [sum(1 for w in mine if w["created_at"][:10] == d) for d in days],
        }
    return out


def _evidence(conn, events: list[dict], wos: list[dict], repairs_n: int, decided_n: int,
              by_session: dict, replies: list, ttfa: list, costs: list,
              downtime_total: float, now: datetime) -> dict:
    days = _days(now)
    commit_via: dict[str, str | None] = {}
    for e in events:
        if e["event"] == "commit" and e.get("session_id"):
            commit_via[e["session_id"]] = e.get("confirmed_via")
    confirmed = len(commit_via)
    voice_confirmed = sum(1 for v in commit_via.values() if v == "voice")
    trend = []
    for d in days:
        mins = []
        for w in wos:
            c, r = _dt(w.get("created_at")), _dt(w.get("resolved_at"))
            if c and r and r >= c and w["resolved_at"][:10] == d:
                mins.append((r - c).total_seconds() / 60)
        trend.append({"date": d, "mttr_minutes": round(sum(mins) / len(mins), 1) if mins else None,
                      "n": len(mins)})
    faults: Counter = Counter()
    for w in wos:
        faults.update(_symptom_tokens(w.get("symptom")))
    top_faults = [{"symptom": s, "count": c}
                  for s, c in sorted(faults.items(), key=lambda kv: (-kv[1], kv[0]))[:5]]
    load: dict[str, dict] = {}
    for r in conn.execute("SELECT name FROM technicians WHERE plant_id=? ORDER BY id",
                          (settings.plant_id,)):
        load[r["name"]] = {"technician": r["name"], "open": 0, "resolved": 0}
    for w in wos:
        name = w.get("technician")
        if not name:
            continue
        row = load.setdefault(name, {"technician": name, "open": 0, "resolved": 0})
        if w.get("status") == "open":
            row["open"] += 1
        elif _is_resolved(w):
            row["resolved"] += 1
    kn = [dict(r) for r in conn.execute(
        "SELECT created_at, approved FROM knowledge WHERE plant_id=?", (settings.plant_id,))]
    growth = [{
        "date": d,
        "captured": sum(1 for w in wos if (w.get("resolved_at") or "")[:10] == d
                        and (w.get("what_worked") or "").strip()),
        "approved": sum(1 for k in kn if k["approved"] and (k["created_at"] or "")[:10] == d),
    } for d in days]
    return {
        "n": {"mttr": repairs_n, "at_machine": decided_n, "cited": len(wos),
              "repeat": len(wos), "sessions": len(by_session), "reply": len(replies),
              "first_audio": len(ttfa), "cost": len(costs), "voice": confirmed},
        "voice_share": round(voice_confirmed / confirmed, 3) if confirmed else None,
        "voice_confirmed_sessions": voice_confirmed,
        "confirmed_sessions": confirmed,
        "mttr_trend": trend,
        "top_faults": top_faults,
        "by_machine": _by_machine(conn, wos, now),
        "technician_load": list(load.values()),
        "knowledge_growth": growth,
        "impact": {
            "downtime_minutes": round(downtime_total, 1),
            "cost_inr": round(downtime_total * settings.downtime_cost_inr_per_min, 2),
            "cost_per_min": settings.downtime_cost_inr_per_min,
            "cost_is_assumption": True,
        },
    }


def kpis(conn: sqlite3.Connection, now: datetime | None = None) -> dict:
    now = now or datetime.now()
    events = _events(conn)
    wos = [dict(r) for r in conn.execute(
        "SELECT w.*, m.line AS line FROM work_orders w LEFT JOIN machines m "
        "ON m.id = w.machine_id WHERE w.plant_id=? ORDER BY w.id", (settings.plant_id,))]

    # Mean time to repair (minutes)
    repairs = []
    for w in wos:
        created, resolved = _dt(w.get("created_at")), _dt(w.get("resolved_at"))
        if created and resolved and resolved >= created:
            repairs.append((resolved - created).total_seconds() / 60)
    mttr = round(sum(repairs) / len(repairs), 1) if repairs else None

    # Downtime minutes per line, this calendar month (open jobs count to now)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    downtime: dict[str, float] = defaultdict(float)
    for w in wos:
        created = _dt(w.get("created_at"))
        if not created:
            continue
        end = _dt(w.get("resolved_at")) or now
        start = max(created, month_start)
        if end > start:
            downtime[w.get("line") or "?"] += (end - start).total_seconds() / 60
    downtime_lines = {k: round(v, 1) for k, v in sorted(downtime.items())}

    # Sessions and their outcomes
    by_session: dict[str, set[str]] = defaultdict(set)
    session_lang: dict[str, str] = {}
    session_start: dict[str, datetime] = {}
    for e in events:
        sid = e.get("session_id")
        if not sid:
            continue
        by_session[sid].add(e["event"])
        if e.get("language") and sid not in session_lang:
            session_lang[sid] = e["language"]
        ts = _dt(e.get("created_at"))
        if ts and sid not in session_start:
            session_start[sid] = ts
    decided = [s for s, ev in by_session.items() if ev & {"commit", "escalate"}]
    at_machine = [s for s in decided if "commit" in by_session[s]
                  and "escalate" not in by_session[s]]
    resolved_at_machine = round(len(at_machine) / len(decided), 3) if decided else None

    cited = [w for w in wos if (w.get("source") or "").strip()]
    cited_rate = round(len(cited) / len(wos), 3) if wos else None

    shifts: Counter = Counter()
    for ts in session_start.values():
        shifts[(ts.date().isoformat(), ts.hour // 8)] += 1
    sessions_per_shift = round(sum(shifts.values()) / len(shifts), 2) if shifts else None

    replies = [e["latency_ms"] for e in events
               if e["event"] in ("diagnose", "refusal", "clarify") and e["latency_ms"] is not None]
    ttfa = [e["latency_ms"] for e in events
            if e["event"] == "first_audio" and e["latency_ms"] is not None]
    costs = [e["cost_inr"] for e in events if e["cost_inr"] is not None]

    language_mix = Counter(session_lang.get(s, "unknown") for s in by_session)

    # 14-day trend for the dashboard sparklines
    trend = []
    for back in range(13, -1, -1):
        day = (now - timedelta(days=back)).date().isoformat()
        trend.append({
            "date": day,
            "sessions": sum(1 for ts in session_start.values() if ts.date().isoformat() == day),
            "work_orders": sum(1 for w in wos if (w.get("created_at") or "")[:10] == day),
            "escalations": sum(1 for e in events
                               if e["event"] == "escalate" and e["created_at"][:10] == day),
        })

    open_wos = sum(1 for w in wos if w.get("status") == "open")
    return {
        "plant_id": settings.plant_id,
        "generated_at": now.isoformat(timespec="seconds"),
        "work_orders": len(wos),
        "open_work_orders": open_wos,
        "resolved_work_orders": len(repairs),
        "mttr_minutes": mttr,
        "downtime_minutes_month": round(sum(downtime.values()), 1),
        "downtime_minutes_by_line": downtime_lines,
        "repeat_fault_rate": repeat_fault_rate(wos),
        "resolved_at_machine_rate": resolved_at_machine,
        "cited_resolution_rate": cited_rate,
        "sessions": len(by_session),
        "sessions_per_shift": sessions_per_shift,
        "reply_p50_ms": percentile(replies, 50),
        "reply_p95_ms": percentile(replies, 95),
        "first_audio_p50_ms": percentile(ttfa, 50),
        "first_audio_p95_ms": percentile(ttfa, 95),
        "avg_cost_inr": round(sum(costs) / len(costs), 4) if costs else None,
        "cost_configured": bool(settings.cost_inr_per_million_in
                                or settings.cost_inr_per_million_out),
        "escalations": sum(1 for e in events if e["event"] == "escalate"),
        "language_mix": dict(language_mix),
        "trend": trend,
        **_evidence(conn, events, wos, len(repairs), len(decided), by_session, replies,
                    ttfa, costs, sum(downtime.values()), now),
        "definitions": {
            "mttr_minutes": "mean minutes from work order created to resolved",
            "downtime_minutes_month": "minutes machines had an open work order this month",
            "repeat_fault_rate": f"work orders with a same-machine, same-symptom order in the "
                                 f"previous {REPEAT_WINDOW_DAYS} days",
            "resolved_at_machine_rate": "sessions that filed a work order without escalation",
            "cited_resolution_rate": "work orders whose fix cites a manual, ticket or chat",
            "sessions_per_shift": "voice/chat sessions per 8-hour shift with any activity",
            "voice_share": "committed sessions whose operator confirmation was spoken "
                           "(confirmed_via=voice) over all committed sessions",
            "at_machine": "same as resolved_at_machine_rate; n.at_machine is the count of "
                          "sessions that ended in a work order or an escalation",
            "mttr_trend": "per resolved day, mean minutes from created to resolved",
            "top_faults": "most frequent comma-separated symptom tokens across work orders",
            "impact": "downtime minutes this month times DOWNTIME_COST_INR_PER_MIN, "
                      "an assumption set by the plant, not a measurement",
        },
    }


# ---------------------------------------------------------------------------
# Safety evidence, machine history, inventory
# ---------------------------------------------------------------------------
def safety(conn: sqlite3.Connection) -> dict:
    """What the system refused to do, and how fast humans reacted."""
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM call_events WHERE plant_id=? ORDER BY id", (settings.plant_id,))]
    blocks = [r for r in rows if r["event"] == "gate_block"]
    by_reason = Counter(r["outcome"] or "unknown" for r in blocks)
    acks = []
    for e in conn.execute(
            "SELECT created_at, acknowledged_at FROM escalations "
            "WHERE plant_id=? AND acknowledged_at IS NOT NULL", (settings.plant_id,)):
        a, b = _dt(e["created_at"]), _dt(e["acknowledged_at"])
        if a and b and b >= a:
            acks.append((b - a).total_seconds() / 60)
    latest = sorted(blocks, key=lambda r: (r["created_at"] or "", r["id"]), reverse=True)[:8]
    return {
        "blocks_total": len(blocks),
        "blocks_by_reason": dict(sorted(by_reason.items())),
        "hazards_stopped": sum(1 for r in rows if r["hazard"]
                               and r["event"] in ("escalate", "gate_block")),
        "refusals": sum(1 for r in rows if r["event"] == "refusal"
                        or r["retrieval_status"] == "no_verified_fix"),
        "source_floor": settings.retrieval_min_semantic,
        "median_ack_minutes": round(statistics.median(acks), 1) if acks else None,
        "ack_n": len(acks),
        "latest_blocks": [
            {"code": r["outcome"], "transcript": r["transcript"],
             "machine_id": r["machine_id"], "created_at": r["created_at"],
             "language": r["language"]}
            for r in latest
        ],
    }


def machine_history(conn: sqlite3.Connection, machine_id: str,
                    now: datetime | None = None) -> dict | None:
    now = now or datetime.now()
    m = conn.execute("SELECT * FROM machines WHERE id=? AND plant_id=?",
                     (machine_id, settings.plant_id)).fetchone()
    if not m:
        return None
    pid = settings.plant_id
    timeline: list[dict] = []
    for t in conn.execute("SELECT * FROM tickets WHERE machine_id=? AND plant_id=?",
                          (machine_id, pid)):
        timeline.append({
            "kind": "ticket", "date": t["date"], "title": t["symptom"],
            "symptom": t["symptom"], "fix": t["fix"], "technician": t["technician"],
            "parts": t["parts_used"], "source": f"Ticket {t['date']}", "status": "closed"})
    wos = [dict(r) for r in conn.execute(
        "SELECT * FROM work_orders WHERE machine_id=? AND plant_id=? ORDER BY id",
        (machine_id, pid))]
    for w in wos:
        timeline.append({
            "kind": "work_order", "date": w["created_at"],
            "title": f"Work order #{w['id']}: {w['symptom']}",
            "symptom": w["symptom"], "fix": w.get("what_worked"),
            "technician": w["technician"], "parts": w["part_sku"],
            "source": f"WO #{w['id']}", "status": w["status"], "id": w["id"]})
    for k in conn.execute("SELECT * FROM knowledge WHERE machine_id=? AND plant_id=?",
                          (machine_id, pid)):
        timeline.append({
            "kind": "knowledge", "date": k["created_at"], "title": k["symptom"],
            "symptom": k["symptom"], "fix": k["what_worked"], "technician": k["author"],
            "parts": k["parts_used"], "source": f"Knowledge #{k['id']}",
            "status": k["status"] or ("approved" if k["approved"] else "pending")})
    for g in conn.execute("SELECT * FROM knowledge_gaps WHERE machine_id=? AND plant_id=?",
                          (machine_id, pid)):
        timeline.append({
            "kind": "gap", "date": g["created_at"], "title": g["query"],
            "symptom": g["query"], "fix": None, "technician": None, "parts": None,
            "source": f"Gap #{g['id']}", "status": "resolved" if g["resolved"] else "open"})
    timeline.sort(key=lambda r: str(r["date"] or ""), reverse=True)

    stats = _by_machine(conn, wos_all(conn), now).get(machine_id, {})
    tokens: Counter = Counter()
    for r in timeline:
        if r["kind"] in ("ticket", "work_order"):
            tokens.update(_symptom_tokens(r["symptom"]))
    return {
        "machine": dict(m),
        "kpis": {
            "work_orders_30d": stats.get("work_orders_30d", 0),
            "mttr_minutes": stats.get("mttr_minutes"),
            "repeats": stats.get("repeats", 0),
            "last_fix": stats.get("last_fix"),
            "last_date": stats.get("last_date"),
            "open_jobs": stats.get("open_jobs", 0),
            "top_symptoms": [{"symptom": s, "count": c} for s, c in
                             sorted(tokens.items(), key=lambda kv: (-kv[1], kv[0]))[:5]],
        },
        "timeline": timeline,
    }


def wos_all(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM work_orders WHERE plant_id=? ORDER BY id", (settings.plant_id,))]


def inventory(conn: sqlite3.Connection, now: datetime | None = None) -> list[dict]:
    cutoff = ((now or datetime.now()) - timedelta(days=30)).isoformat(timespec="seconds")
    used = {r["part_sku"]: r["c"] for r in conn.execute(
        "SELECT part_sku, COUNT(*) c FROM work_orders WHERE plant_id=? AND part_sku IS NOT NULL "
        "AND created_at>=? GROUP BY part_sku", (settings.plant_id, cutoff))}
    out = []
    for r in conn.execute("SELECT * FROM parts WHERE plant_id=? ORDER BY sku",
                          (settings.plant_id,)):
        row = dict(r)
        row["used_30d"] = used.get(row["sku"], 0)
        available = (row["stock"] or 0) - (row["reserved"] or 0)
        # Flag when one or none is left, or when the last 30 days' usage would
        # empty the shelf within REORDER_LEAD_DAYS (supplier lead time).
        row["cover_days"] = (round(available / (row["used_30d"] / 30), 1)
                             if row["used_30d"] else None)
        row["reorder"] = available <= 1 or (
            row["cover_days"] is not None and row["cover_days"] < REORDER_LEAD_DAYS)
        out.append(row)
    return out
