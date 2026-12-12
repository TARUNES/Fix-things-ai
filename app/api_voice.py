"""Live voice, chat and dashboard APIs.

POST /api/session     -> signed short-lived token + sid + available modes
WS   /ws/call?token=  -> 16 kHz PCM frames in, 24 kHz PCM + JSON events out
GET  /api/events      -> Server-Sent Events for the supervisor dashboard
GET  /api/kpis, /api/live-calls, /api/languages, /api/modes
GET  /api/calls/{sid}/summary
POST /api/escalations/{id}/ack
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import time
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import PlainTextResponse, StreamingResponse

from . import db, metrics, service
from .events import bus
from .languages import language_catalog, normalise_language
from .models import SessionIn
from .settings import settings
from .voice.call import CALLS, CallController, live_calls
from .voice.fake_live import DemoBrain, FakeLiveBackend

router = APIRouter()

MAX_FRAME_BYTES = 64 * 1024
MAX_TEXT_CHARS = 500
WS_CLOSE_BAD_TOKEN = 4401
WS_CLOSE_BUSY = 1013
WS_CLOSE_TOO_BIG = 1009


# ---------------------------------------------------------------------------
# Backend selection (overridable in tests)
# ---------------------------------------------------------------------------
def _genai_importable() -> bool:
    try:
        import google.genai  # noqa: F401, PLC0415
        return True
    except ImportError:
        return False


def voice_mode() -> str:
    if settings.live_enabled and _genai_importable():
        return "live"
    return "scripted"


def default_backend_factory(language: str) -> Any:
    if voice_mode() == "live":
        from .voice.genai_live import GenAILiveBackend  # noqa: PLC0415
        return GenAILiveBackend(settings)
    return FakeLiveBackend(lambda: DemoBrain(language))


backend_factory = default_backend_factory


# ---------------------------------------------------------------------------
# Tokens: HMAC(sid|exp|lang|machine) with the session secret
# ---------------------------------------------------------------------------
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign_token(sid: str, language: str, machine_id: str | None,
               ttl: int | None = None) -> str:
    exp = int(time.time()) + int(ttl or settings.ws_token_seconds)
    payload = json.dumps({"sid": sid, "exp": exp, "lang": language,
                          "machine": machine_id or ""}, separators=(",", ":")).encode()
    sig = hmac.new(settings.session_secret.encode(), payload, hashlib.sha256).digest()
    return f"{_b64(payload)}.{_b64(sig)}"


def verify_token(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    try:
        raw_payload, raw_sig = token.split(".", 1)
        payload = _unb64(raw_payload)
        expected = hmac.new(settings.session_secret.encode(), payload, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(raw_sig)):
            return None
        data = json.loads(payload)
    except (ValueError, json.JSONDecodeError):
        return None
    if int(data.get("exp", 0)) < time.time():
        return None
    return data


def _same_origin(origin: str | None, host: str | None) -> bool:
    """Browsers send Origin on WebSockets; it must match our host."""
    if not origin:
        return True  # non-browser clients (tests, CLI)
    if origin == "null" or not host:
        return False
    return origin.split("://", 1)[-1].rstrip("/") == host


# ---------------------------------------------------------------------------
# Session + modes
# ---------------------------------------------------------------------------
@router.get("/api/modes")
def modes() -> dict:
    return {"chat": settings.chat_enabled, "call": settings.call_enabled,
            "voice": voice_mode(), "push_to_talk": service.retriever.gemini.available,
            "browser_speech": True, "plant": settings.plant_name}


@router.get("/api/languages")
def languages() -> list[dict]:
    return language_catalog()


@router.post("/api/session")
def create_session(body: SessionIn | None = None) -> dict:
    body = body or SessionIn()
    language = normalise_language(body.language)
    machine_id = (body.machine_id or "").upper() or None
    if machine_id and not service.machine(machine_id):
        raise HTTPException(400, {"error": "unknown_machine",
                                  "instruction": f"Unknown machine {machine_id}"})
    sid = body.resume_sid if (body.resume_sid and len(body.resume_sid) <= 32
                              and body.resume_sid.isalnum()) else uuid.uuid4().hex[:12]
    return {"token": sign_token(sid, language, machine_id), "sid": sid,
            "language": language, "machine_id": machine_id,
            "modes": {"chat": settings.chat_enabled, "call": settings.call_enabled},
            "voice": voice_mode(), "push_to_talk": service.retriever.gemini.available,
            "max_seconds": settings.max_session_seconds, "plant": settings.plant_name}


# ---------------------------------------------------------------------------
# WebSocket call
# ---------------------------------------------------------------------------
@router.websocket("/ws/call")
async def ws_call(ws: WebSocket) -> None:
    claims = verify_token(ws.query_params.get("token"))
    if not claims or not _same_origin(ws.headers.get("origin"), ws.headers.get("host")):
        await ws.close(code=WS_CLOSE_BAD_TOKEN)
        return
    sid = claims["sid"]
    existing = CALLS.get(sid)
    if existing is None and len(CALLS) >= settings.max_concurrent_calls:
        await ws.close(code=WS_CLOSE_BUSY)
        return
    await ws.accept()
    if existing is not None:  # a second tab takes over the call
        await existing.end("replaced")

    send_lock = asyncio.Lock()

    async def send_json(msg: dict) -> None:
        async with send_lock:
            await ws.send_text(json.dumps(msg, default=str))

    async def send_bytes(data: bytes) -> None:
        async with send_lock:
            await ws.send_bytes(data)

    language = normalise_language(claims.get("lang"))
    ctl = CallController(sid, send_json, send_bytes, backend_factory(language),
                         language=language, machine_id=claims.get("machine") or None)
    await send_json({"type": "ready", "sid": sid, "voice": voice_mode(),
                     "backend": getattr(ctl.backend, "name", "unknown"),
                     "language": language})
    await ctl.start()
    reason = "disconnected"
    try:
        while not ctl.ended:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            data = msg.get("bytes")
            if data is not None:
                if len(data) > MAX_FRAME_BYTES:
                    reason = "frame_too_large"
                    await ws.close(code=WS_CLOSE_TOO_BIG)
                    break
                await ctl.on_client_audio(data)
                continue
            text = msg.get("text")
            if text is None:
                continue
            if len(text) > MAX_TEXT_CHARS * 4:
                continue
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                if "text" in payload:
                    payload["text"] = str(payload["text"])[:MAX_TEXT_CHARS]
                await ctl.on_client_message(payload)
    except WebSocketDisconnect:
        pass
    except RuntimeError:  # receive after close
        pass
    finally:
        await ctl.end(reason)
        with contextlib.suppress(Exception):
            await ws.close()


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
@router.get("/api/events")
async def events(request: Request, after: int = 0, once: bool = False):
    last = request.headers.get("last-event-id")
    start = int(last) if last and last.isdigit() else after

    def fmt(ev: dict) -> str:
        return f"id: {ev['seq']}\nevent: {ev['kind']}\ndata: {json.dumps(ev, default=str)}\n\n"

    if once:  # polling fallback and tests
        body = "".join(fmt(ev) for ev in bus.replay(start))
        return PlainTextResponse(body or ": no events\n\n", media_type="text/event-stream")

    async def stream():
        queue = bus.subscribe()
        try:
            yield "retry: 3000\n\n"
            for ev in bus.replay(start):
                yield fmt(ev)
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=15)
                    yield fmt(ev)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/api/live-calls")
def get_live_calls() -> list[dict]:
    return live_calls()


@router.get("/api/kpis")
def get_kpis() -> dict:
    data = metrics.kpis(service.conn)
    data["live_calls"] = len(CALLS)
    return data


@router.post("/api/escalations/{escalation_id}/ack")
def ack_escalation(escalation_id: int) -> dict:
    row = service.conn.execute("SELECT id FROM escalations WHERE id=? AND plant_id=?",
                               (escalation_id, settings.plant_id)).fetchone()
    if not row:
        raise HTTPException(404, "escalation not found")
    with service.WRITE_LOCK:
        service.conn.execute(
            "UPDATE escalations SET status='acknowledged', acknowledged_at=? WHERE id=?",
            (service.now(), escalation_id))
        service.conn.commit()
    bus.publish("escalation_ack", "", escalation_id=escalation_id)
    return {"action": "acknowledged", "escalation_id": escalation_id}


def call_summary(sid: str) -> dict:
    conn = service.conn
    events_rows = db.rows_to_dicts(conn.execute(
        "SELECT created_at, event, machine_id, outcome, retrieval_status, latency_ms, "
        "language, sources_json, actions_json, transcript FROM call_events "
        "WHERE session_id=? AND plant_id=? ORDER BY id", (sid, settings.plant_id)))
    transcript = db.rows_to_dicts(conn.execute(
        "SELECT created_at, role, text FROM call_transcripts WHERE session_id=? "
        "AND plant_id=? ORDER BY id", (sid, settings.plant_id)))
    work_orders = db.rows_to_dicts(conn.execute(
        "SELECT id, machine_id, symptom, priority, technician, part_sku, status, created_at "
        "FROM work_orders WHERE session_id=? AND plant_id=? ORDER BY id",
        (sid, settings.plant_id)))
    escalations = db.rows_to_dicts(conn.execute(
        "SELECT id, reasons, status, created_at FROM escalations WHERE session_id=? "
        "AND plant_id=? ORDER BY id", (sid, settings.plant_id)))
    sources: list[dict] = []
    actions: list[dict] = []
    for ev in events_rows:
        for s in json.loads(ev.pop("sources_json") or "[]"):
            if s.get("source") not in {x.get("source") for x in sources}:
                sources.append(s)
        actions.extend(json.loads(ev.pop("actions_json") or "[]"))
    if not transcript:
        transcript = [{"created_at": e["created_at"], "role": "user", "text": e["transcript"]}
                      for e in events_rows if e.get("transcript")]
    if not (events_rows or transcript or work_orders):
        raise HTTPException(404, "no record of that call")
    machine_id = next((e["machine_id"] for e in events_rows if e.get("machine_id")), None)
    language = next((e["language"] for e in events_rows if e.get("language")), None)
    return {"session_id": sid, "machine_id": machine_id, "language": language,
            "sources": sources, "actions": actions, "work_orders": work_orders,
            "escalations": escalations, "events": events_rows, "transcript": transcript}


def _summary_markdown(s: dict) -> str:
    lines = [f"# ShopFloor Voice call {s['session_id']}", "",
             f"- Machine: {s['machine_id'] or 'unknown'}",
             f"- Language: {s['language'] or 'unknown'}", "", "## Sources"]
    lines += [f"- {x.get('source')}: {x.get('fix')}" for x in s["sources"]] or ["- none"]
    lines += ["", "## Actions"]
    lines += [f"- {a.get('label')}" for a in s["actions"]] or ["- none"]
    lines += ["", "## Work orders"]
    lines += [f"- WO#{w['id']} {w['machine_id']} {w['symptom']} [{w['priority']}] "
              f"{w['status']}" for w in s["work_orders"]] or ["- none"]
    if s["escalations"]:
        lines += ["", "## Escalations"]
        lines += [f"- #{e['id']} {e['reasons']} ({e['status']})" for e in s["escalations"]]
    lines += ["", "## Transcript"]
    lines += [f"- **{t['role']}**: {t['text']}" for t in s["transcript"]] or ["- none"]
    return "\n".join(lines) + "\n"


@router.get("/api/calls/{sid}/summary")
def get_call_summary(sid: str, format: str = "json"):
    summary = call_summary(sid)
    if format == "md":
        return PlainTextResponse(
            _summary_markdown(summary), media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="call-{sid}.md"'})
    return summary
