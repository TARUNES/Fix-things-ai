"""Read-only questions operators and supervisors ask: what machines are there, what is the
status of one, who is fixing it and on what number, what was done before, and stock.

These are industry-neutral: everything comes from the data in the store, so they work for a
CNC shop, a textile mill, a pump house or any other plant.
"""

from __future__ import annotations

from app.domain.store import Store

OPEN_STATUSES = ("open", "pending_review")


def _tech_index(store: Store) -> dict[str, dict]:
    return {t["id"]: t for t in store.list("technicians")}


def _contact(tech: dict | None) -> str:
    if not tech:
        return ""
    return tech.get("whatsapp_number") or tech.get("telegram_chat_id") or ""


def machine_state(store: Store, machine_id: str, open_orders: list[dict] | None = None) -> str:
    """running | job_open | down. 'down' when a critical/high job is open."""
    orders = open_orders if open_orders is not None else [
        w for w in store.list("work_orders", where=[("machine_id", "==", machine_id)])
        if w["status"] in OPEN_STATUSES]
    if any(w["priority"] in ("critical", "high") for w in orders):
        return "down"
    return "job_open" if orders else "running"


def list_machines(store: Store, query: str = "", limit: int = 6) -> dict:
    """A short list. Never returns every machine: it caps the list and reports how many more."""
    machines = [m for m in store.list("machines") if m.get("active", True)]
    q = query.strip().lower()
    if q:
        machines = [m for m in machines
                    if q in m["name"].lower() or q == m.get("type", "").lower()
                    or any(q in a.lower() for a in m.get("aliases", []))]
    machines.sort(key=lambda m: (m.get("type", ""), m["name"]))
    open_by_machine: dict[str, int] = {}
    for w in store.list("work_orders"):
        if w["status"] in OPEN_STATUSES:
            open_by_machine[w["machine_id"]] = open_by_machine.get(w["machine_id"], 0) + 1

    shown = machines[:limit]
    items = [{"machine_id": m["id"], "name": m["name"], "type": m.get("type", ""),
              "state": machine_state(store, m["id"]),
              "open_jobs": open_by_machine.get(m["id"], 0)} for m in shown]
    more = len(machines) - len(shown)
    types = sorted({m.get("type", "") for m in machines if m.get("type")})
    instruction = ("Read out only these few by name, do not list everything. "
                   + (f"Mention there are {more} more and offer to narrow by type "
                      f"({', '.join(types)})." if more else "That is all of them."))
    return {"total": len(machines), "shown": items, "more": max(0, more), "types": types,
            "instruction": instruction}


def machine_status(store: Store, machine_id: str) -> dict:
    """Open jobs (with who and their number), machine state, and the last repair."""
    machine = store.get("machines", machine_id)
    if not machine:
        return {"error": "not_found", "instruction": "Use resolve_machine first."}
    techs = _tech_index(store)
    orders = store.list("work_orders", where=[("machine_id", "==", machine_id)])
    open_orders = [w for w in orders if w["status"] in OPEN_STATUSES]
    open_orders.sort(key=lambda w: w["created_at"], reverse=True)

    def job(w: dict) -> dict:
        tech = techs.get(w["assignee"])
        return {"wo_id": w["id"], "priority": w["priority"], "status": w["status"],
                "description": w["description"],
                "assignee": (tech or {}).get("name", w["assignee"]),
                "contact": _contact(tech), "created": w["created_at"][:10]}

    last = _last_repair(store, machine_id, techs)
    state = machine_state(store, machine_id, open_orders)
    state_word = {"running": "running normally", "job_open": "has an open job",
                  "down": "likely down (a high-priority job is open)"}[state]
    return {
        "machine_id": machine_id, "name": machine["name"], "type": machine.get("type", ""),
        "state": state, "open_jobs": [job(w) for w in open_orders], "last_repair": last,
        "instruction": (f"Say the machine is {state_word}. "
                        + (f"Name the {len(open_orders)} open job(s) with priority and who is "
                           "assigned; give the technician's number only if asked. "
                           if open_orders else "Say there are no open jobs. ")
                        + ("Mention the last repair briefly." if last else "")),
    }


def _last_repair(store: Store, machine_id: str, techs: dict) -> dict | None:
    """Most recent evidence of a past repair: a closed work order, or a past ticket."""
    candidates: list[dict] = []
    for w in store.list("work_orders", where=[("machine_id", "==", machine_id)]):
        if w["status"] == "closed":
            tech = techs.get(w["assignee"])
            candidates.append({"date": w["updated_at"][:10], "what": w["description"],
                               "who": (tech or {}).get("name", w["assignee"]),
                               "source": w["id"]})
    seen: set[str] = set()
    for c in store.list("knowledge_chunks", where=[("machine_id", "==", machine_id)]):
        if c["source_type"] != "ticket" or not c.get("date") or c["source_ref"] in seen:
            continue
        seen.add(c["source_ref"])
        candidates.append({"date": c["date"][:10], "what": c["text"][:160],
                           "who": "", "source": c["source_ref"]})
    if not candidates:
        return None
    return max(candidates, key=lambda c: c["date"])


def service_history(store: Store, machine_id: str, limit: int = 3) -> dict:
    """Recent repairs for a machine, newest first: when, what, who. Short by design."""
    machine = store.get("machines", machine_id)
    if not machine:
        return {"error": "not_found", "instruction": "Use resolve_machine first."}
    techs = _tech_index(store)
    events: list[dict] = []
    for w in store.list("work_orders", where=[("machine_id", "==", machine_id)]):
        tech = techs.get(w["assignee"])
        events.append({"date": w["created_at"][:10], "what": w["description"] or "work order",
                       "who": (tech or {}).get("name", w["assignee"]),
                       "status": w["status"], "ref": w["id"]})
    seen: set[str] = set()
    for c in store.list("knowledge_chunks", where=[("machine_id", "==", machine_id)]):
        if c["source_type"] != "ticket" or not c.get("date") or c["source_ref"] in seen:
            continue
        seen.add(c["source_ref"])
        events.append({"date": c["date"][:10], "what": c["text"][:160], "who": "",
                       "status": "past", "ref": c["source_ref"]})
    events.sort(key=lambda e: e["date"], reverse=True)
    top = events[:limit]
    return {"machine_id": machine_id, "name": machine["name"], "count": len(events),
            "events": top, "more": max(0, len(events) - len(top)),
            "instruction": ("Summarise these few repairs briefly (date, what, who). "
                            "Do not read every field; keep it to one sentence each.")}
