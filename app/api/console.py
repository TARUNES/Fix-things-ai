"""Supervisor console API: login, live events, calls, approvals, metrics, join links."""

from __future__ import annotations

import asyncio
import hmac
import json

import segno
from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse

from app import auth
from app.api.deps import COOKIE, get_container, require_supervisor
from app.container import Container
from app.domain.models import now_iso
from app.ingest.pipeline import index_note
from app.metrics import compute_metrics
from app.tools.lookups import OPEN_STATUSES, machine_state

router = APIRouter()
_throttle = auth.LoginThrottle()


# ---------------------------------------------------------------- auth
@router.post("/api/auth/login")
async def login(request: Request, response: Response, body: dict = Body(...),
                c: Container = Depends(get_container)) -> dict:
    ip = request.client.host if request.client else "?"
    if _throttle.blocked(ip):
        raise HTTPException(429, "too many attempts; wait a few minutes")
    given = str(body.get("passcode", ""))
    if not hmac.compare_digest(given.encode(), c.settings.supervisor_passcode.encode()):
        _throttle.fail(ip)
        raise HTTPException(401, "wrong passcode")
    _throttle.reset(ip)
    ttl = c.settings.supervisor_cookie_hours * 3600
    token = auth.sign(c.settings.session_secret, {"t": "sup"}, ttl)
    response.set_cookie(COOKIE, token, max_age=ttl, httponly=True, samesite="strict",
                        secure=c.settings.is_prod, path="/")
    return {"ok": True}


@router.post("/api/auth/logout")
async def logout(response: Response) -> dict:
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/api/auth/me", dependencies=[Depends(require_supervisor)])
async def me(c: Container = Depends(get_container)) -> dict:
    return {"ok": True, "plant": c.runtime()["plant_name"], "env": c.settings.app_env,
            "open": c.settings.open_console}


# ---------------------------------------------------------------- live events (SSE)
@router.get("/api/events", dependencies=[Depends(require_supervisor)])
async def events(request: Request, after: int = 0, c: Container = Depends(get_container)):
    bus = c.bus
    last_id = request.headers.get("last-event-id")
    after = int(last_id) if last_id and last_id.isdigit() else after

    async def stream():
        queue = bus.subscribe()
        try:
            for ev in bus.replay(after):
                yield f"id: {ev['seq']}\ndata: {json.dumps(ev, default=str)}\n\n"
            while not await request.is_disconnected():
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=15)
                    yield f"id: {ev['seq']}\ndata: {json.dumps(ev, default=str)}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------- calls / work orders
def _summary(s: dict) -> dict:
    keys = ("id", "started_at", "ended_at", "status", "machine", "machine_id", "outcome",
            "hazard", "escalations", "wo_id", "operator", "duration_s")
    out = {k: s.get(k) for k in keys}
    out["ttfa_ms"] = s["latencies_ms"][-1] if s.get("latencies_ms") else None
    return out


@router.get("/api/calls", dependencies=[Depends(require_supervisor)])
async def list_calls(c: Container = Depends(get_container)) -> list[dict]:
    docs = await asyncio.to_thread(c.store.list, "sessions", None, "started_at", True, 100)
    return [_summary(d) for d in docs]


@router.get("/api/calls/{call_id}", dependencies=[Depends(require_supervisor)])
async def get_call(call_id: str, c: Container = Depends(get_container)) -> dict:
    doc = await asyncio.to_thread(c.store.get, "sessions", call_id)
    if not doc:
        raise HTTPException(404, "call not found")
    return doc


@router.get("/api/work-orders", dependencies=[Depends(require_supervisor)])
async def work_orders(c: Container = Depends(get_container)) -> list[dict]:
    return await asyncio.to_thread(c.store.list, "work_orders", None, "created_at", True, 100)


@router.get("/api/floor", dependencies=[Depends(require_supervisor)])
async def floor(c: Container = Depends(get_container)) -> dict:
    """Live machine-status board: every machine with its state and open-job count."""
    def build() -> dict:
        machines = sorted([m for m in c.store.list("machines") if m.get("active", True)],
                          key=lambda m: (m.get("type", ""), m["name"]))
        open_by: dict[str, list[dict]] = {}
        techs = {t["id"]: t["name"] for t in c.store.list("technicians")}
        for w in c.store.list("work_orders"):
            if w["status"] in OPEN_STATUSES:
                open_by.setdefault(w["machine_id"], []).append(w)
        rows = []
        for m in machines:
            jobs = open_by.get(m["id"], [])
            rows.append({
                "machine_id": m["id"], "name": m["name"], "type": m.get("type", ""),
                "state": machine_state(c.store, m["id"], jobs), "open_jobs": len(jobs),
                "top": sorted(jobs, key=lambda w: w["priority"])[0] if jobs else None,
                "assignee": techs.get(jobs[0]["assignee"], "") if jobs else "",
            })
        counts = {s: sum(1 for r in rows if r["state"] == s) for s in ("running", "job_open", "down")}
        return {"machines": rows, "counts": counts}

    return await asyncio.to_thread(build)


@router.get("/api/escalations", dependencies=[Depends(require_supervisor)])
async def escalations(c: Container = Depends(get_container)) -> list[dict]:
    return await asyncio.to_thread(c.store.list, "escalations", None, "created_at", True, 50)


# ---------------------------------------------------------------- approvals (learning loop)
@router.get("/api/approvals", dependencies=[Depends(require_supervisor)])
async def approvals(status: str = "pending", c: Container = Depends(get_container)) -> list[dict]:
    notes = await asyncio.to_thread(
        c.store.list, "pending_notes", [("status", "==", status)], "created_at", False)
    for n in notes:
        wo = c.store.get("work_orders", n.get("work_order_id", "")) or {}
        n["work_order"] = {"id": wo.get("id", ""), "description": wo.get("description", ""),
                           "priority": wo.get("priority", "")}
        n["machine"] = (c.store.get("machines", n.get("machine_id", "")) or {}).get("name", "")
    return notes


@router.put("/api/approvals/{note_id}", dependencies=[Depends(require_supervisor)])
async def edit_note(note_id: str, body: dict = Body(...),
                    c: Container = Depends(get_container)) -> dict:
    text = str(body.get("draft_text", "")).strip()
    if not text:
        raise HTTPException(422, "note text is empty")
    updated = c.store.update("pending_notes", note_id,
                             lambda d: {**d, "draft_text": text[:800]} if d["status"] == "pending"
                             else None)
    if not updated:
        raise HTTPException(404, "note not found")
    return updated


@router.post("/api/approvals/{note_id}/{decision}", dependencies=[Depends(require_supervisor)])
async def decide(note_id: str, decision: str, body: dict = Body(default_factory=dict),
                 c: Container = Depends(get_container)) -> dict:
    if decision not in ("approve", "reject"):
        raise HTTPException(404)
    note = c.store.get("pending_notes", note_id)
    if not note:
        raise HTTPException(404, "note not found")
    if note["status"] != "pending":
        raise HTTPException(409, f"note already {note['status']}")
    if text := str(body.get("draft_text", "")).strip():
        note["draft_text"] = text[:800]
    status = "approved" if decision == "approve" else "rejected"
    note.update(status=status, decided_at=now_iso(), decided_by="supervisor")
    if decision == "approve":
        machine = c.store.get("machines", note.get("machine_id", ""))
        await asyncio.to_thread(index_note, c.store, c.embedder, note, machine, now_iso()[:10])
    c.store.put("pending_notes", note_id, note)
    if note.get("work_order_id"):
        c.store.update("work_orders", note["work_order_id"],
                       lambda d: {**d, "status": "closed", "updated_at": now_iso()})
    c.bus.publish("approval_decided", "", note_id=note_id, status=status)
    return note


# ---------------------------------------------------------------- metrics + join links
@router.get("/api/metrics", dependencies=[Depends(require_supervisor)])
async def metrics(c: Container = Depends(get_container)) -> dict:
    docs = await asyncio.to_thread(c.store.list, "sessions", None, "started_at", True, 1000)
    return compute_metrics(docs)


@router.post("/api/operator/link", dependencies=[Depends(require_supervisor)])
async def operator_link(request: Request, body: dict = Body(default_factory=dict),
                        c: Container = Depends(get_container)) -> dict:
    label = str(body.get("label", "")).strip()[:40] or "operator"
    hours = max(1, min(int(body.get("hours", c.settings.pair_token_hours)), 24 * 90))
    token = auth.sign(c.settings.session_secret, {"t": "pair", "label": label}, hours * 3600)
    base = str(request.base_url).rstrip("/")
    url = f"{base}/?t={token}"
    qr = segno.make(url, error="m").svg_inline(scale=4, border=2, dark="#000", light="#fff")
    return {"url": url, "qr_svg": qr, "label": label, "valid_hours": hours}
