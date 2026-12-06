"""One operator call: browser WebSocket <-> Live session, with the safety logic around it."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from array import array
from collections.abc import Awaitable, Callable

from app.container import CallSlot, Container
from app.domain.models import now_iso
from app.obs import log_event
from app.voice.hazard import detect_hazards
from app.voice.live import (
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
from app.voice.prompt import TOOL_SPECS, system_instruction
from app.voice.router import ToolRouter
from app.voice.state import CallState, GateRejection

log = logging.getLogger("fixthings.call")

SendJson = Callable[[dict], Awaitable[None]]
SendBytes = Callable[[bytes], Awaitable[None]]

VOICE_RMS = 500  # int16 RMS above this counts as the operator speaking (used for latency only)
RESUME_GRACE_S = 120
MAX_RECONNECTS = 3


def rms(pcm: bytes) -> float:
    samples = array("h")
    samples.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
    if not samples:
        return 0.0
    step = max(1, len(samples) // 160)  # subsample: cheap and enough to detect speech
    picked = samples[::step]
    return (sum(s * s for s in picked) / len(picked)) ** 0.5


def describe_live_error(exc: Exception) -> str:
    """A readable reason for a failed Live connection (HTTP status and server message)."""
    parts = [type(exc).__name__]
    response = getattr(exc, "response", None)  # websockets InvalidStatus carries the response
    status = getattr(response, "status_code", None)
    if status:
        parts.append(f"HTTP {status}")
        body = getattr(response, "body", b"") or b""
        if body:
            parts.append(body.decode("utf-8", "replace")[:300])
    message = str(exc)
    if message and message not in " ".join(parts):
        parts.append(message[:300])
    return ": ".join(parts)


def is_garbled(text: str) -> bool:
    text = text.strip()
    return bool(text) and sum(ch.isalpha() for ch in text) < 2


class CallController:
    def __init__(self, container: Container, session_id: str, send_json: SendJson,
                 send_bytes: SendBytes, state: CallState | None = None,
                 operator_label: str = "") -> None:
        self.c = container
        self.sid = session_id
        self._send_json, self._send_bytes = send_json, send_bytes
        self.resumed = state is not None
        runtime = container.runtime()
        self.state = state or CallState(session_id, plant=runtime["plant_name"])
        self.operator_label = operator_label
        self.router = ToolRouter(container, self.state, self._emit)
        self.router.on_handoff = self._handoff
        self._live = None
        self._ready = asyncio.Event()
        self._closing = False
        self._tasks: set[asyncio.Task] = set()
        self._runner: asyncio.Task | None = None
        self._ui_state = ""
        self._turn_audio = False
        self._user_buf = ""
        self._user_open = False
        self._agent_open = False
        self._last_voice = 0.0
        self._last_input_text = 0.0
        self._pending_response = False
        self._last_live_error = ""
        self._chat_enabled = runtime["chat_enabled"]
        self._greeting = runtime["greeting"]
        self._cap = runtime["max_session_seconds"]
        self._limit = runtime["unintelligible_limit"]

    # ------------------------------------------------------------------ emit / persist
    async def _emit(self, kind: str, **data) -> None:
        """Fan out one event to the operator's screen and the supervisor console."""
        with contextlib.suppress(Exception):
            await self._send_json({"type": kind, **data})
        self.c.bus.publish(kind, self.sid, **data)

    async def _set_state(self, ui_state: str) -> None:
        if ui_state != self._ui_state:
            self._ui_state = ui_state
            with contextlib.suppress(Exception):
                await self._send_json({"type": "state", "state": ui_state})

    def _doc(self) -> dict:
        s = self.state
        price_in, price_out = (self.c.settings.cost_inr_per_million_tokens_in,
                               self.c.settings.cost_inr_per_million_tokens_out)
        cost = None
        if (price_in or price_out) and (s.tokens_in or s.tokens_out):
            cost = round((s.tokens_in * price_in + s.tokens_out * price_out) / 1e6, 4)
        return {
            "id": self.sid, "started_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(s.started_at)),
            "ended_at": now_iso() if s.ended else "", "status": "ended" if s.ended else "live",
            "plant": s.plant, "operator": self.operator_label,
            "machine_id": (s.machine or {}).get("id", ""),
            "machine": (s.machine or {}).get("name", ""),
            "transcript": s.transcript[-200:], "sources": s.sources, "actions": s.actions[-100:],
            "latencies_ms": s.latencies_ms, "hazard": s.hazard_active, "hazards": s.hazards,
            "escalations": s.escalations, "wo_id": s.wo_id, "outcome": s.outcome,
            "tokens_in": s.tokens_in, "tokens_out": s.tokens_out, "cost_inr": cost,
            "retrieval_status": s.last_retrieval_status,
            "duration_s": round(time.time() - s.started_at, 1),
            "confirmations": s.confirmation_log,
        }

    async def _persist(self) -> None:
        with contextlib.suppress(Exception):
            await asyncio.to_thread(self.c.store.put, "sessions", self.sid, self._doc())

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        slot = self.c.calls.get(self.sid)
        if slot is None:
            slot = self.c.calls[self.sid] = CallSlot(state=self.state)
        slot.controller, slot.detached_at = self, None
        if not self.resumed:
            await self._emit("call_started", operator=self.operator_label, plant=self.state.plant)
        await self._set_state("connecting")
        self._runner = self._spawn(self._live_runner())
        self._spawn(self._ticker())
        self._spawn(self._cap_timer())

    async def _live_runner(self) -> None:
        failures = 0
        instruction = system_instruction(self.state.plant)
        while not self._closing:
            try:
                handle = self.state.resumption_handle or None
                async with self.c.live.connect(instruction, TOOL_SPECS, handle,
                                               self.c.live_options()) as live:
                    self._live = live
                    self._ready.set()
                    await self._set_state("listening")
                    await self._on_connected(handle is not None)
                    failures = 0
                    async for ev in live.events():
                        await self._on_event(ev)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._last_live_error = describe_live_error(exc)
                log.warning("live session error: %s", self._last_live_error)
            finally:
                self._ready.clear()
                self._live = None
            if self._closing:
                break
            failures += 1
            if failures > MAX_RECONNECTS:
                await self._emit("error", code="live_unavailable",
                                 message="The AI service is unavailable. Please call the supervisor.",
                                 detail=self._last_live_error)
                await self.end("live_unavailable")
                return
            with contextlib.suppress(Exception):
                await self._send_json({"type": "reconnecting"})
            await asyncio.sleep(min(1.0 * failures, 3.0))

    async def _on_connected(self, resumed_handle: bool) -> None:
        if self.resumed or resumed_handle:
            msg = ("[SYSTEM] The connection dropped and is restored. Say briefly that you are back "
                   "and continue where you left off. Do not repeat everything.")
        elif self._greeting:
            msg = (f"[SYSTEM] The operator just connected. Greet them by saying: "
                   f"\"{self._greeting}\"")
        else:
            msg = ("[SYSTEM] The operator just connected. Greet them in one short Tanglish "
                   "sentence and ask which machine has a problem.")
        self.resumed = True
        await self._send_to_model(msg)

    async def _send_to_model(self, text: str) -> None:
        if self._live is not None:
            with contextlib.suppress(Exception):
                await self._live.send_text(text)

    async def detach(self) -> None:
        """Client dropped: keep the call for a short grace period so it can resume."""
        if self._closing or self.state.ended:
            return
        self._closing = True
        await self._cancel_tasks()
        slot = self.c.calls.get(self.sid)
        if slot:
            slot.controller, slot.detached_at = None, time.time()
        await self._persist()
        asyncio.get_running_loop().call_later(
            RESUME_GRACE_S, lambda: asyncio.ensure_future(self._expire_if_detached()))

    async def _expire_if_detached(self) -> None:
        slot = self.c.calls.get(self.sid)
        if slot and slot.controller is None and not self.state.ended:
            await self._finalize("disconnected")

    async def end(self, reason: str = "operator_ended") -> None:
        if self._closing and self.state.ended:
            return
        self._closing = True
        await self._cancel_tasks()
        await self._finalize(reason)

    async def _cancel_tasks(self) -> None:
        me = asyncio.current_task()
        tasks = [t for t in self._tasks if t is not me]
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t

    def _outcome(self) -> str:
        s = self.state
        if s.wo_id and s.notify_result and s.notify_result.get("status") == "sent":
            return "completed"
        if s.wo_id:
            return "completed_partial"
        if s.escalations:
            return "escalated"
        if s.last_retrieval_status == "no_verified_fix":
            return "no_verified_fix"
        return "abandoned"

    async def _finalize(self, reason: str) -> None:
        s = self.state
        if s.ended:
            return
        s.ended = True
        s.outcome = self._outcome()
        self.c.calls.pop(self.sid, None)
        await self._persist()
        await self._emit("call_ended", reason=reason, outcome=s.outcome, wo_id=s.wo_id)
        log_event("call_ended", session_id=self.sid, outcome=s.outcome, reason=reason,
                  duration_s=round(time.time() - s.started_at, 1),
                  ttfa_ms=s.latencies_ms[-1] if s.latencies_ms else None,
                  escalations=len(s.escalations), tokens_in=s.tokens_in, tokens_out=s.tokens_out)

    async def _cap_timer(self) -> None:
        remaining = max(0.5, self._cap - (time.time() - self.state.started_at))
        lead = min(30.0, remaining / 2)
        await asyncio.sleep(remaining - lead)
        await self._send_to_model(f"[SYSTEM] About {int(lead)} seconds remain in this call. Wrap "
                                  "up and summarise what was done.")
        await asyncio.sleep(lead)
        await self._emit("error", code="session_cap", message="Call time limit reached.")
        await self.end("session_cap")

    async def _ticker(self) -> None:
        """Show 'thinking' when the operator has stopped and the agent has not started."""
        while True:
            await asyncio.sleep(0.2)
            if self._pending_response and self._ui_state == "listening":
                last = max(self._last_voice, self._last_input_text)
                if last and time.monotonic() - last > 0.7:
                    await self._set_state("thinking")

    # ------------------------------------------------------------------ from the browser
    async def on_client_audio(self, pcm: bytes) -> None:
        if self._closing:
            return
        if rms(pcm) > VOICE_RMS:
            self._last_voice = time.monotonic()
            self._pending_response = True
            self.state.on_user_input()
        if self._ready.is_set() and self._live is not None:
            with contextlib.suppress(Exception):
                await self._live.send_audio(pcm)

    async def on_client_message(self, msg: dict) -> None:
        kind = msg.get("type")
        if kind == "end":
            await self.end("operator_ended")
        elif kind == "confirm":
            await self._button_confirm()
        elif kind == "correct":
            await self._send_to_model(
                "[OPERATOR TAPPED CORRECT] The operator wants to change the work order. Ask what "
                "to change, call draft_work_order with the corrections and read it back again.")
        elif kind == "hazard_ack":
            log_event("hazard_ack", session_id=self.sid)
        elif kind == "text" and self._chat_enabled:
            text = str(msg.get("text", ""))[:500]
            if text.strip():
                self._last_input_text = time.monotonic()
                self._pending_response = True
                self.state.on_user_input()
                await self._on_user_text(text, whole=True)
                await self._send_to_model(text)

    async def _button_confirm(self) -> None:
        d = self.state.draft
        if d is None:
            return
        try:
            self.router.confirm_by_button(d.digest)
        except GateRejection as rej:
            await self._send_json({"type": "notice", "code": rej.code})
            return
        await self._emit("readback_confirmed", via="button")
        await self._send_to_model(
            "[OPERATOR TAPPED YES] The operator confirmed the read-back on the screen. It is "
            "confirmed. Now call create_work_order, then reserve_spare if the draft has a spare, "
            "then notify_technician, and tell the result in one sentence.")

    # ------------------------------------------------------------------ from the model
    async def _on_event(self, ev) -> None:
        if isinstance(ev, AudioOut):
            await self._on_audio(ev.data)
        elif isinstance(ev, InputText):
            self._last_input_text = time.monotonic()
            self._pending_response = True
            self.state.on_user_input()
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
            await self._send_json({"type": "interrupted"})
            await self._set_state("listening")
        elif isinstance(ev, TurnComplete):
            await self._on_turn_complete()
        elif isinstance(ev, ResumptionHandle):
            self.state.resumption_handle = ev.handle
        elif isinstance(ev, Usage):
            self.state.tokens_in = max(self.state.tokens_in, ev.tokens_in)
            self.state.tokens_out = max(self.state.tokens_out, ev.tokens_out)
        elif isinstance(ev, GoAway):
            log_event("live_goaway", session_id=self.sid, seconds=ev.seconds)

    async def _on_audio(self, data: bytes) -> None:
        await self._model_started()
        if not self._turn_audio:
            self._turn_audio = True
            ref = self._last_voice or self._last_input_text
            if ref:
                ttfa = int((time.monotonic() - ref) * 1000)
                self.state.latencies_ms.append(ttfa)
                await self._emit("latency", ttfa_ms=ttfa)
            await self._set_state("speaking")
        with contextlib.suppress(Exception):
            await self._send_bytes(data)

    async def _model_started(self) -> None:
        """First sign of the model responding: close out the operator's utterance."""
        self._pending_response = False
        if self._user_buf:
            if is_garbled(self._user_buf):
                self.state.bad_turns += 1
                if self.state.bad_turns >= self._limit:
                    await self._handoff()
            self._user_buf = ""
        self._user_open = False

    async def _on_turn_complete(self) -> None:
        await self._model_started()
        self.state.on_model_turn_complete()
        self._turn_audio = False
        self._agent_open = False
        await self._send_json({"type": "turn_end"})
        await self._set_state("listening")
        await self._persist()

    # ------------------------------------------------------------------ transcript + hazards
    async def _on_user_text(self, text: str, whole: bool = False) -> None:
        if not text:
            return
        if self._user_open and not whole:
            self.state.transcript[-1]["text"] += text
        else:
            self.state.transcript.append({"role": "user", "text": text, "at": now_iso()})
        self._user_open = not whole
        self._agent_open = False
        self._user_buf += text
        await self._emit("caption", role="user", text=text)
        hazards = detect_hazards(self._user_buf[-240:])
        if hazards and not self.state.hazard_active:
            await self._trigger_hazard(hazards)

    async def _on_agent_text(self, text: str) -> None:
        if not text:
            return
        if self._agent_open:
            self.state.transcript[-1]["text"] += text
        else:
            self.state.transcript.append({"role": "agent", "text": text, "at": now_iso()})
        self._agent_open = True
        await self._emit("caption", role="agent", text=text)

    async def _trigger_hazard(self, hazards: list[str]) -> None:
        s = self.state
        s.hazard_active = True
        s.hazards = sorted(set(s.hazards) | set(hazards))
        # Pending read-back and its confirmation are void: nothing may be filed on a hazard.
        s.confirmed = False
        await self._emit("hazard", active=True, hazards=hazards)
        log_event("hazard_detected", session_id=self.sid, hazards=hazards)
        res = await self.router.escalate(f"Hazard reported by operator: {', '.join(hazards)}",
                                         "critical", dedupe="hazard")
        reached = "been informed" if res["notified"] else "NOT yet been reached"
        await self._send_to_model(
            f"[SYSTEM ALERT] Hazard detected: {', '.join(hazards)}. Escalation {res['ticket']} is "
            f"open and the supervisor has {reached}. Right now, tell the operator in one short "
            "sentence to stop the machine safely and step away. Give no repair, electrical or "
            "hot-oil steps.")
        await self._persist()

    async def _handoff(self) -> None:
        await self._emit("handoff", reason="unintelligible")
        await self._send_to_model("[SYSTEM] The operator could not be understood twice. Offer to "
                                  "connect the supervisor now.")

    async def _run_tool(self, ev: ToolCall) -> None:
        t0 = time.monotonic()
        result = await self.router.dispatch(ev.name, ev.args)
        log_event("tool_call", session_id=self.sid, tool=ev.name,
                  ok="error" not in result, ms=int((time.monotonic() - t0) * 1000))
        if self._live is not None:
            with contextlib.suppress(Exception):
                await self._live.send_tool_response(ev.id, ev.name, result)
        await self._persist()
