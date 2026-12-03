"""notify_technician and escalate_supervisor."""

from __future__ import annotations

import logging

from app.adapters.messaging import Messenger
from app.config import Settings
from app.domain.models import now_iso
from app.domain.store import Store
from app.events import EventBus
from app.obs import log_event

log = logging.getLogger("fixthings.notify")


def _contact(settings: Settings, tech: dict) -> str:
    if settings.messenger == "telegram":
        return tech.get("telegram_chat_id", "")
    return tech.get("whatsapp_number", "")


async def notify_technician(
    store: Store,
    messenger: Messenger,
    settings: Settings,
    *,
    technician_id: str,
    wo_id: str,
    summary: str,
) -> dict:
    tech = store.get("technicians", technician_id)
    wo = store.get("work_orders", wo_id)
    if not tech or not wo:
        return {"status": "failed", "error": "technician or work order not found"}
    machine = store.get("machines", wo["machine_id"]) or {"name": wo["machine_id"]}
    text = (
        f"{wo_id} | {machine['name']} | {wo['priority'].upper()}\n{summary}\n"
        f"Assigned to {tech['name']}."
    )
    params = [wo_id, machine["name"], wo["priority"], summary[:200]]
    result = await messenger.send(
        _contact(settings, tech), text,
        template=settings.whatsapp_template_work_order if settings.messenger == "whatsapp" else None,
        params=params,
    )
    if result.ok:
        store.update("work_orders", wo_id,
                     lambda d: {**d, "technician_notified": True, "updated_at": now_iso()})
        return {"status": "sent", "technician": tech["name"]}
    log.warning("notify failed for %s: %s", technician_id, result.error)
    return {"status": "failed", "technician": tech["name"], "error": result.error}


async def escalate_supervisor(
    store: Store,
    messenger: Messenger,
    settings: Settings,
    bus: EventBus,
    *,
    reason: str,
    machine_id: str = "",
    severity: str = "high",
    session_id: str = "",
    dedupe_key: str = "",
) -> dict:
    """Open an escalation ticket, message the supervisor and alert the console.

    `dedupe_key` makes repeated triggers in one call (model + gateway both detect the same
    hazard) return the same ticket instead of paging the supervisor twice.
    """
    if dedupe_key:
        claimed = store.create("escalation_keys", dedupe_key, {"ticket": ""})
        if not claimed:
            existing = store.get("escalation_keys", dedupe_key) or {}
            if existing.get("ticket"):
                return {"ticket": existing["ticket"], "notified": existing.get("notified", False),
                        "duplicate": True}

    store.create("counters", "escalations", {"value": 0})
    number = store.update("counters", "escalations", lambda d: {**d, "value": d["value"] + 1})["value"]
    ticket = f"ESC-{number}"
    machine = (store.get("machines", machine_id) or {}).get("name", machine_id or "unknown machine")
    text = f"ESCALATION {ticket} [{severity.upper()}] {machine}: {reason}"
    result = await messenger.send(
        settings.supervisor_contact, text,
        template=(settings.whatsapp_template_escalation
                  if settings.messenger == "whatsapp" else None),
        params=[severity.upper(), machine, reason[:200]],
    )
    record = {
        "id": ticket, "reason": reason, "machine_id": machine_id, "severity": severity,
        "session_id": session_id, "notified": result.ok, "error": result.error,
        "created_at": now_iso(),
    }
    store.put("escalations", ticket, record)
    if dedupe_key:
        store.update("escalation_keys", dedupe_key,
                     lambda d: {**d, "ticket": ticket, "notified": result.ok})
    bus.publish("escalation", session_id, ticket=ticket, reason=reason, severity=severity,
                machine=machine, notified=result.ok)
    log_event("escalation", ticket=ticket, severity=severity, notified=result.ok,
              session_id=session_id)
    return {"ticket": ticket, "notified": result.ok, "duplicate": False}
