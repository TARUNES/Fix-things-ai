"""Operator-facing endpoints: join a call and the call WebSocket."""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from urllib.parse import urlparse

from fastapi import APIRouter, Body, Depends, HTTPException, WebSocket, WebSocketDisconnect

from app import auth
from app.api.deps import get_container
from app.container import Container
from app.voice.call import CallController

router = APIRouter()
MAX_AUDIO_FRAME = 64 * 1024


@router.post("/api/session")
async def create_session(body: dict = Body(default_factory=dict),
                         c: Container = Depends(get_container)) -> dict:
    """Issue a short-lived WebSocket token. Requires a pairing token unless open access is on."""
    s = c.settings
    label = "local"
    pair = body.get("pair")
    if pair:
        payload = auth.verify(s.session_secret, pair, "pair")
        if not payload:
            raise HTTPException(401, "this join link has expired; ask your supervisor for a new one")
        label = payload.get("label", "operator")
    elif not s.open_operator_access:
        raise HTTPException(401, "scan the join link from your supervisor")

    sid = uuid.uuid4().hex[:12]
    resume = body.get("resume")
    if resume:
        slot = c.calls.get(str(resume))
        if slot and slot.detached_at and not slot.state.ended:
            sid = str(resume)
    token = auth.sign(s.session_secret, {"t": "ws", "sid": sid, "label": label}, s.ws_token_seconds)
    runtime = c.runtime()
    return {"token": token, "sid": sid, "resumed": sid == resume,
            "plant": runtime["plant_name"],
            "modes": {"chat": runtime["chat_enabled"], "call": runtime["call_enabled"]},
            # "scripted" = the test stand-in, which cannot hear; the screen warns about it.
            "voice": "live" if s.live_backend == "genai" else "scripted",
            "max_seconds": runtime["max_session_seconds"]}


@router.get("/api/modes")
async def modes(c: Container = Depends(get_container)) -> dict:
    """Public: which ways of talking to the agent are switched on (no secrets)."""
    r = c.runtime()
    return {"chat": r["chat_enabled"], "call": r["call_enabled"], "plant": r["plant_name"]}


def _same_origin(ws: WebSocket) -> bool:
    origin = ws.headers.get("origin")
    if not origin:
        return True  # non-browser clients (tests, scripts) send no Origin
    return urlparse(origin).netloc == ws.headers.get("host", "")


@router.websocket("/ws/call")
async def call_socket(ws: WebSocket) -> None:
    c: Container = ws.app.state.container
    payload = auth.verify(c.settings.session_secret, ws.query_params.get("token"), "ws")
    if not payload or not _same_origin(ws):
        await ws.close(code=4401)
        return
    sid = payload["sid"]
    slot = c.calls.get(sid)
    active = sum(1 for x in c.calls.values() if x.controller is not None)
    if (slot is None or slot.controller is not None) and active >= c.settings.max_concurrent_calls:
        await ws.close(code=1013)  # try again later
        return
    await ws.accept()

    send_lock = asyncio.Lock()

    async def send_json(data: dict) -> None:
        async with send_lock:
            await ws.send_text(json.dumps(data, ensure_ascii=False, default=str))

    async def send_bytes(data: bytes) -> None:
        async with send_lock:
            await ws.send_bytes(data)

    state = slot.state if slot and slot.detached_at and not slot.state.ended else None
    if slot and slot.controller is not None:  # a second tab: drop the old connection
        with contextlib.suppress(Exception):
            await slot.controller.detach()
    ctl = CallController(c, sid, send_json, send_bytes, state=state,
                         operator_label=payload.get("label", ""))
    await ctl.start()
    await send_json({"type": "ready", "sid": sid, "resumed": state is not None})
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                if len(msg["bytes"]) <= MAX_AUDIO_FRAME:
                    await ctl.on_client_audio(msg["bytes"])
            elif msg.get("text"):
                try:
                    data = json.loads(msg["text"])
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict):
                    await ctl.on_client_message(data)
                if ctl.state.ended:
                    break
    except WebSocketDisconnect:
        pass
    finally:
        if not ctl.state.ended:
            await ctl.detach()
        with contextlib.suppress(Exception):
            await ws.close()
