"""One live call: Gemini Live (or the scripted backend) <-> browser.

Responsibilities kept in code, not in the prompt:
  * hazard scan on every operator caption and typed message -> latch + escalate
  * voice evidence: a read-back is "spoken" only when the model's turn that
    delivered it completes; operator input after that is the reply
  * button Yes/Change go through the same gated commit
  * reconnect (3 tries), session cap, metrics and transcript persistence
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from array import array
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from .. import scope, service
from ..events import bus
from ..gate import GateRejection
from ..languages import HAZARD_LINES, LANGUAGES, detect_hazards, normalise_language
from ..settings import settings
from .genai_live import describe_live_error
from .live import (
    AudioOut,
    GoAway,
    InputText,
    Interrupted,
    OutputText,
    ResumptionHandle,
    ToolCall,
    TurnComplete,
    Usage,
)
from .prompt import TOOL_SPECS, system_instruction
from .router import CallState, VoiceRouter

log = logging.getLogger("shopfloor.voice.call")

MAX_RECONNECTS = 3
VOICE_RMS = 500
RESUME_GRACE_S = 120.0

SendJson = Callable[[dict], Awaitable[None]]
SendBytes = Callable[[bytes], Awaitable[None]]

# sid -> controller, for concurrency limits and the dashboard.
CALLS: dict[str, CallController] = {}
# sid -> (resumption handle, detached_at): lets a dropped call continue.
RESUME: dict[str, tuple[str, float]] = {}


def rms(pcm: bytes) -> float:
    samples = array("h")
    samples.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
    if not samples:
        return 0.0
    step = max(1, len(samples) // 160)
    picked = samples[::step]
    return (sum(s * s for s in picked) / len(picked)) ** 0.5


def _persist_line(sid: str, role: str, text: str) -> None:
    with contextlib.suppress(Exception):
        with service.WRITE_LOCK:
            service.conn.execute(
                "INSERT INTO call_transcripts (plant_id, session_id, created_at, role, text) "
                "VALUES (?,?,?,?,?)",
                (settings.plant_id, sid, service.now(), role, text[:2000]))
            service.conn.commit()


class CallController:
    def __init__(self, sid: str, send_json: SendJson, send_bytes: SendBytes, backend: Any,
                 *, language: str = "ta", machine_id: str | None = None,
                 channel: str = "live") -> None:
        self.sid = sid
        self._send_json, self._send_bytes = send_json, send_bytes
        self.backend = backend
        self.state = CallState(sid, language, machine_id)
        self.router = VoiceRouter(self.state, self._emit)
        self.router.on_handoff = self._handoff
        self.channel = channel
        self.started_at = time.time()
        self.started_iso = datetime.now().isoformat(timespec="seconds")
        self.ui_state = ""
        self.last_caption = ""
        self.last_latency_ms: int | None = None
        self.tokens_in = self.tokens_out = 0
        self.resumption_handle = (RESUME.pop(sid, ("", 0))[0]) or None
        self.resumed = self.resumption_handle is not None
        self._live: Any = None
        self._ready = asyncio.Event()
        self._closing = False
        self.ended = False
        self._tasks: set[asyncio.Task] = set()
        self._turn_audio = False
        self._user_open = self._agent_open = False
        self._user_buf = ""
        self._scope_flagged = False
        self._last_voice = 0.0
        self._last_input = 0.0
        self._pending_response = False
        self.last_error = ""

    # ------------------------------------------------------------------ emit
    async def _emit(self, kind: str, **data: Any) -> None:
        with contextlib.suppress(Exception):
            await self._send_json({"type": kind, **data})
        meta = {"channel": self.channel, "language": self.state.language,
                "machine_id": self.state.machine_id}
        meta.update({k: v for k, v in data.items() if k != "session_id"})
        bus.publish(kind, self.sid, **meta)

    async def _set_state(self, ui_state: str) -> None:
        if ui_state != self.ui_state:
            self.ui_state = ui_state
            await self._emit("state", state=ui_state)

    def summary(self) -> dict:
        return {"session_id": self.sid, "machine_id": self.state.machine_id,
                "language": self.state.language, "state": self.ui_state,
                "started_at": self.started_iso,
                "duration_s": round(time.time() - self.started_at, 1),
                "latency_ms": self.last_latency_ms, "last_caption": self.last_caption[-200:],
                "hazard": self.state.hazard_active, "channel": self.channel,
                "backend": getattr(self.backend, "name", "unknown"),
                "outcome": self.state.outcome}

    # ------------------------------------------------------------------ lifecycle
    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def start(self) -> None:
        CALLS[self.sid] = self
        await self._emit("call_started", resumed=self.resumed, plant=settings.plant_name,
                         backend=getattr(self.backend, "name", "unknown"))
        await self._set_state("connecting")
        self._spawn(self._live_runner())
        self._spawn(self._ticker())
        self._spawn(self._cap_timer())

    async def _live_runner(self) -> None:
        failures = 0
        try:
            roster = await asyncio.to_thread(service.machine_roster)
        except Exception:
            roster = ""
        instruction = system_instruction(settings.plant_name, self.state.language,
                                         machines=roster)
        while not self._closing:
            try:
                async with self.backend.connect(instruction, TOOL_SPECS,
                                                self.resumption_handle, None) as live:
                    self._live = live
                    self._ready.set()
                    await self._set_state("listening")
                    await self._on_connected()
                    failures = 0
                    async for ev in live.events():
                        await self._on_event(ev)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = describe_live_error(exc)
                log.warning("live session error: %s", self.last_error)
            finally:
                self._ready.clear()
                self._live = None
            if self._closing:
                break
            failures += 1
            if failures > MAX_RECONNECTS:
                await self._emit("error", code="live_unavailable",
                                 message="Live voice is unavailable. Switching to push-to-talk.",
                                 detail=self.last_error[:300])
                await self.end("live_unavailable")
                return
            with contextlib.suppress(Exception):
                await self._send_json({"type": "reconnecting", "attempt": failures})
            await asyncio.sleep(min(0.2 * failures, 1.0))

    async def _on_connected(self) -> None:
        if self.resumed:
            msg = ("[SYSTEM] The connection dropped and is restored. Say briefly that you are "
                   "back and continue where you left off.")
        else:
            machine = ""
            if self.state.machine_id:
                try:
                    brief = await asyncio.to_thread(service.machine_brief, self.state.machine_id)
                except Exception:
                    brief = ""
                # Context for a machine-specific greeting ("PUMP-2 la enna problem?").
                machine = (f" The operator scanned the QR for {self.state.machine_id}; that is "
                           f"the machine. Facts: {brief or self.state.machine_id}. Ask what is "
                           "wrong with it by name; do not read these facts out unless asked.")
            lang = LANGUAGES[normalise_language(self.state.language)]["name"]
            msg = ("[SYSTEM] The operator just connected. Greet them in one short sentence in "
                   f"{lang} and ask which machine has a problem.{machine}")
        self.resumed = True
        await self.send_to_model(msg)

    async def send_to_model(self, text: str) -> None:
        if self._live is not None:
            log.debug("to_model text", extra={"fields": {"session_id": self.sid,
                                                          "text": text[:120]}})
            try:
                await self._live.send_text(text)
            except Exception as exc:  # noqa: BLE001
                log.warning("send to model failed: %s", describe_live_error(exc))

    async def wait_ready(self, timeout: float = 5.0) -> bool:
        try:
            await asyncio.wait_for(self._ready.wait(), timeout)
            return True
        except asyncio.TimeoutError:
            return False

    async def end(self, reason: str = "operator_ended") -> None:
        if self.ended:
            return
        self._closing = True
        self.ended = True
        me = asyncio.current_task()
        tasks = [t for t in self._tasks if t is not me]
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t
        CALLS.pop(self.sid, None)
        if reason == "disconnected" and self.resumption_handle:
            RESUME[self.sid] = (self.resumption_handle, time.time())
        await self._emit("call_ended", reason=reason, outcome=self.state.outcome,
                         wo_id=self.state.last_wo_id,
                         duration_s=round(time.time() - self.started_at, 1))
        service.event(event="call_end", session_id=self.sid, machine_id=self.state.machine_id,
                      outcome=self.state.outcome, tokens_in=self.tokens_in,
                      tokens_out=self.tokens_out, hazard=self.state.hazard_active,
                      language=self.state.language, channel=self.channel)

    async def _cap_timer(self) -> None:
        cap = max(1.0, float(settings.max_session_seconds))
        lead = min(30.0, cap / 2)
        await asyncio.sleep(cap - lead)
        await self.send_to_model(f"[SYSTEM] About {int(lead)} seconds remain in this call. "
                                 "Wrap up and summarise what was done.")
        await asyncio.sleep(lead)
        await self._emit("error", code="session_cap", message="Call time limit reached.")
        await self.end("session_cap")

    async def _ticker(self) -> None:
        while True:
            await asyncio.sleep(0.2)
            if self._pending_response and self.ui_state == "listening":
                last = max(self._last_voice, self._last_input)
                if last and time.monotonic() - last > 0.7:
                    await self._set_state("thinking")

    # ------------------------------------------------------------------ browser -> server
    async def on_client_audio(self, pcm: bytes) -> None:
        if self._closing:
            return
        if rms(pcm) > VOICE_RMS:
            self._last_voice = time.monotonic()
            self._pending_response = True
        if self._ready.is_set() and self._live is not None:
            log.debug("to_model audio", extra={"fields": {"bytes": len(pcm)}})
            with contextlib.suppress(Exception):
                await self._live.send_audio(pcm)

    async def on_client_message(self, msg: dict) -> None:
        kind = msg.get("type")
        if kind == "end":
            await self.end("operator_ended")
        elif kind == "confirm":
            await self._button_confirm()
        elif kind == "correct":
            await self.send_to_model(
                "[OPERATOR TAPPED CORRECT] The operator wants to change the work order. Ask what "
                "to change, call correct_work_order with their words and read it back again.")
        elif kind == "hazard_ack":
            bus.publish("hazard_ack", self.sid)
        elif kind == "language":
            self.state.language = normalise_language(msg.get("language"))
            await self.send_to_model(f"[SYSTEM] The operator switched the app language to "
                                     f"{self.state.language}. Reply in that language now.")
        elif kind == "text" and settings.chat_enabled:
            text = str(msg.get("text", ""))[:500].strip()
            if text:
                self._last_input = time.monotonic()
                self._pending_response = True
                await self._on_user_text(text, whole=True)
                verdict = (scope.classify(text, machine_id=None)
                           if not self.state.hazard_active else "in_scope")
                if verdict != "in_scope":
                    # Typed text never reaches the model when it is out of scope.
                    await self._scope_block(verdict, text)
                    await self.send_to_model(
                        f"[SYSTEM] Scope check: the operator typed something {verdict.replace('_', ' ')}"
                        f" (not shown to you). Do not answer it. Say exactly, in their language: "
                        f"{scope.reply(self.state.language)}")
                else:
                    await self.send_to_model(text)

    async def _button_confirm(self) -> None:
        digest = self.state.draft_digest
        if not digest:
            await self._send_json({"type": "notice", "code": "no_draft"})
            return
        try:
            res = await self.router.commit(digest, via="button")
        except GateRejection as rej:
            await self._send_json({"type": "notice", "code": rej.code,
                                   "message": rej.instruction})
            return
        lang = LANGUAGES[normalise_language(self.state.language)]["name"]
        await self.send_to_model(
            "[OPERATOR TAPPED YES] The operator confirmed on screen and the work order is "
            "already filed. Do not call confirm_and_commit. Tell the operator the result in one "
            f"short sentence in {lang} (translate these facts, do not read them word for word): "
            f"{res['reply']}")

    # ------------------------------------------------------------------ model -> server
    async def _on_event(self, ev: Any) -> None:
        if isinstance(ev, AudioOut):
            await self._on_audio(ev.data)
        elif isinstance(ev, InputText):
            self._last_input = time.monotonic()
            self._pending_response = True
            await self._on_user_text(ev.text)
        elif isinstance(ev, OutputText):
            await self._model_started()
            await self._on_agent_text(ev.text)
        elif isinstance(ev, ToolCall):
            await self._model_started()
            await self._set_state("thinking")
            self._spawn(self._run_tool(ev))
        elif isinstance(ev, Interrupted):
            self._turn_audio = False
            await self._emit("interrupted")
            await self._set_state("listening")
        elif isinstance(ev, TurnComplete):
            await self._on_turn_complete()
        elif isinstance(ev, ResumptionHandle):
            self.resumption_handle = ev.handle
        elif isinstance(ev, Usage):
            self.tokens_in = max(self.tokens_in, ev.tokens_in)
            self.tokens_out = max(self.tokens_out, ev.tokens_out)
        elif isinstance(ev, GoAway):
            log.info("live go_away for %s", self.sid)

    async def _on_audio(self, data: bytes) -> None:
        await self._model_started()
        if not self._turn_audio:
            self._turn_audio = True
            ref = self._last_voice or self._last_input
            if ref:
                ttfa = int((time.monotonic() - ref) * 1000)
                self.last_latency_ms = ttfa
                await self._emit("latency", ttfa_ms=ttfa)
                service.event(event="first_audio", session_id=self.sid, latency_ms=ttfa,
                              language=self.state.language, channel=self.channel)
            await self._set_state("speaking")
        with contextlib.suppress(Exception):
            await self._send_bytes(data)

    async def _model_started(self) -> None:
        self._pending_response = False
        self._user_open = False
        self._user_buf = ""
        self._scope_flagged = False

    async def _on_turn_complete(self) -> None:
        await self._model_started()
        # The read-back now counts as spoken: only replies AFTER this confirm.
        if self.state.readback_pending:
            spoken = await asyncio.to_thread(service.mark_readback_spoken, self.sid)
            self.state.readback_pending = not spoken and self.state.readback_pending
            if spoken:
                await self._emit("readback_spoken", digest=self.state.draft_digest)
        self._turn_audio = False
        self._agent_open = False
        await self._emit("turn_end")
        await self._set_state("listening")

    # ------------------------------------------------------------------ transcript + hazards
    async def _on_user_text(self, text: str, whole: bool = False) -> None:
        if not text:
            return
        self._user_buf = (self._user_buf + " " + text) if not whole else text
        self._agent_open = False
        self.last_caption = f"Operator: {text}"
        await self._emit("caption", role="user", text=text, whole=whole)
        await asyncio.to_thread(_persist_line, self.sid, "user", text)
        # Any operator words after a spoken read-back are the reply.
        await asyncio.to_thread(service.mark_operator_input, self.sid)
        hazards = detect_hazards(self._user_buf[-240:])
        if hazards and not self.state.hazard_active:
            await self._trigger_hazard(hazards, self._user_buf[-240:])
            return
        # Spoken words reach the model directly, so for speech the server can only
        # correct it: once per turn, after enough words to judge.
        if not whole and not self._scope_flagged and not self.state.hazard_active:
            buf = self._user_buf[-300:]
            verdict = scope.classify(buf)
            if verdict == "prompt_injection" or (verdict == "out_of_scope"
                                                 and len(buf.split()) >= 5):
                self._scope_flagged = True
                await self._scope_block(verdict, buf)
                await self.send_to_model(
                    f"[SYSTEM] Scope check: the operator's last words look {verdict.replace('_', ' ')}. "
                    "If they are not about this plant's machines, do not answer; say in one sentence "
                    "that you only help with this plant's machines and ask which machine has a "
                    "problem. If they are about a machine, help normally.")

    async def _scope_block(self, verdict: str, text: str) -> None:
        await asyncio.to_thread(service.log_gate_block, verdict, session_id=self.sid,
                                machine_id=self.state.machine_id, transcript=text[:300],
                                language=self.state.language, channel=self.channel)
        await self._emit("action", tool="scope", status="rejected",
                         detail="Off-topic blocked" if verdict == "out_of_scope"
                         else "Rule change blocked")

    async def _on_agent_text(self, text: str) -> None:
        if not text:
            return
        self.last_caption = f"Agent: {text}"
        self._agent_open = True
        await self._emit("caption", role="agent", text=text)
        await asyncio.to_thread(_persist_line, self.sid, "agent", text)

    async def _trigger_hazard(self, hazards: list[str], transcript: str) -> None:
        self.state.hazard_active = True
        self.state.outcome = "escalated"
        reasons = [f"Hazard reported: {', '.join(hazards)}"]
        esc = await asyncio.to_thread(service.latch_session_hazard, self.sid, reasons,
                                      transcript, self.state.machine_id)
        service.event(event="escalate", session_id=self.sid, machine_id=self.state.machine_id,
                      outcome="escalated", hazard=True, transcript=transcript,
                      language=self.state.language, channel=self.channel)
        ticket = (esc or {}).get("id")
        await self._emit("hazard", active=True, hazards=hazards, escalation=ticket,
                         message=HAZARD_LINES.get(self.state.language, HAZARD_LINES["en"]))
        await self._emit("escalation_status", ticket=ticket, reasons=reasons,
                         severity="critical", notified=True)
        await self.send_to_model(
            f"[SYSTEM ALERT] Hazard detected: {', '.join(hazards)}. Escalation #{ticket} is open "
            "and the supervisor has been alerted. Right now tell the operator in ONE short "
            "sentence in their language to stop the machine safely and step away. Give no "
            "repair, electrical or hot-oil steps. Do not file anything.")

    async def _handoff(self) -> None:
        await self._emit("handoff", reason="unintelligible")

    async def _run_tool(self, ev: ToolCall) -> None:
        started = time.monotonic()
        result = await self.router.dispatch(ev.name, ev.args)
        log.info("tool_call", extra={"fields": {
            "session_id": self.sid, "tool": ev.name, "ok": "error" not in result,
            "code": result.get("error"), "ms": int((time.monotonic() - started) * 1000)}})
        if self._live is not None:
            try:
                await self._live.send_tool_response(ev.id, ev.name, _jsonable(result))
            except Exception as exc:  # noqa: BLE001
                log.warning("tool response failed: %s", describe_live_error(exc))


def _jsonable(value: Any) -> Any:
    """Tool responses must be plain JSON: drop None, stringify the rest."""
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items() if v is not None}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value if v is not None]
    if isinstance(value, str | int | float | bool):
        return value
    return str(value)


def live_calls() -> list[dict]:
    return [c.summary() for c in list(CALLS.values())]
