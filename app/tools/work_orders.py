"""create_work_order and reserve_spare. Both are idempotent and safe under concurrency."""

from __future__ import annotations

import time

from app.domain.models import WorkOrder, now_iso
from app.domain.store import Store


class UnknownReference(ValueError):
    pass


def _next_number(store: Store, start: int) -> int:
    store.create("counters", "work_orders", {"value": start - 1})
    result = store.update("counters", "work_orders", lambda d: {**d, "value": d["value"] + 1})
    return result["value"]


def create_work_order(
    store: Store,
    *,
    machine_id: str,
    priority: str,
    assignee: str,
    description: str,
    idempotency_key: str,
    session_id: str = "",
    spare_part_id: str = "",
    est_downtime_min: int | None = None,
    number_start: int = 1000,
) -> dict:
    """Create a work order once per idempotency key; retries return the same order."""
    if not store.get("machines", machine_id):
        raise UnknownReference(f"machine '{machine_id}' not found")
    if not store.get("technicians", assignee):
        raise UnknownReference(f"technician '{assignee}' not found")

    claimed = store.create("idempotency", idempotency_key, {"wo_id": "", "at": now_iso()})
    if not claimed:
        # Another call (or a retry) owns this key. Wait briefly for it to finish writing.
        for _ in range(40):
            claim = store.get("idempotency", idempotency_key)
            if claim and claim.get("wo_id"):
                wo = store.get("work_orders", claim["wo_id"])
                return {**wo, "duplicate": True}
            time.sleep(0.05)
        raise RuntimeError("work order creation is in progress; retry shortly")

    number = _next_number(store, number_start)
    wo = WorkOrder(
        id=f"WO-{number}",
        machine_id=machine_id,
        priority=priority,  # type: ignore[arg-type]
        assignee=assignee,
        description=description,
        created_by_session=session_id,
        idempotency_key=idempotency_key,
        spare_part_id=spare_part_id,
        est_downtime_min=est_downtime_min,
    ).to_doc()
    store.put("work_orders", wo["id"], wo)
    store.update("idempotency", idempotency_key, lambda d: {**d, "wo_id": wo["id"]})
    return {**wo, "duplicate": False}


def reserve_spare(store: Store, *, part_id: str, qty: int, wo_id: str) -> dict:
    """Reserve stock atomically. Returns reserved=False (never raises) when stock is short."""
    if qty < 1:
        raise ValueError("qty must be at least 1")
    if not store.get("work_orders", wo_id):
        raise UnknownReference(f"work order '{wo_id}' not found")
    item = store.get("inventory", part_id)
    if not item:
        raise UnknownReference(f"part '{part_id}' not found")

    key = f"{wo_id}:{part_id}"
    if not store.create("reservations", key, {"wo_id": wo_id, "part_id": part_id, "qty": qty,
                                              "at": now_iso()}):
        existing = store.get("inventory", part_id)
        return {
            "reserved": True,
            "duplicate": True,
            "part_id": part_id,
            "name": existing["name"],
            "remaining": existing["qty"] - existing["reserved"],
        }

    outcome: dict = {}

    def take(doc: dict) -> dict | None:
        available = doc["qty"] - doc["reserved"]
        if available < qty:
            outcome.update(reserved=False, remaining=available)
            return None
        doc["reserved"] += qty
        outcome.update(reserved=True, remaining=doc["qty"] - doc["reserved"])
        return doc

    store.update("inventory", part_id, take)
    if not outcome["reserved"]:
        store.delete("reservations", key)  # nothing was taken, allow a later retry
        return {"reserved": False, "part_id": part_id, "name": item["name"],
                "remaining": outcome["remaining"]}
    store.update("work_orders", wo_id,
                 lambda d: {**d, "spare_part_id": part_id, "spare_reserved": True,
                            "updated_at": now_iso()})
    return {"reserved": True, "part_id": part_id, "name": item["name"],
            "remaining": outcome["remaining"], "duplicate": False}


def stock_status(store: Store, part_id: str) -> dict | None:
    item = store.get("inventory", part_id)
    if not item:
        return None
    return {"part_id": part_id, "name": item["name"], "remaining": item["qty"] - item["reserved"]}
