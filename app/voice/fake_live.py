"""Scripted stand-in for Gemini Live: tests and the offline demo.

It cannot hear audio. It understands typed text (the chat window) and drives
the same tools a real model would, so every server-side rule is exercised.
Tests can also push events directly with `push(...)`.
"""
from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from ..languages import HAZARD_LINES, is_affirmative, is_negative_confirmation
from .live import AudioOut, InputText, LiveEvent, OutputText, ToolCall, TurnComplete

SILENCE_24K = b"\x00\x00" * 2400  # 100 ms of silence: stand-in audio


class FakeLiveSession:
    def __init__(self, brain: Any | None = None) -> None:
        self._queue: asyncio.Queue = asyncio.Queue()
        self.brain = brain
        self.sent_text: list[str] = []
        self.tool_responses: list[tuple[str, str, dict]] = []
        self.audio_frames = 0
        self._ids = 0

    # -- controller -> model -------------------------------------------------
    async def send_audio(self, pcm16k: bytes) -> None:
        self.audio_frames += 1

    async def send_text(self, text: str) -> None:
        self.sent_text.append(text)
        if self.brain:
            await self.brain.on_text(self, text)

    async def send_tool_response(self, call_id: str, name: str, response: dict) -> None:
        self.tool_responses.append((call_id, name, response))
        if self.brain:
            await self.brain.on_tool_response(self, name, response)

    # -- model -> controller -------------------------------------------------
    def push(self, ev: LiveEvent | BaseException) -> None:
        self._queue.put_nowait(ev)

    def say(self, text: str, *, done: bool = True) -> None:
        self.push(OutputText(text))
        self.push(AudioOut(SILENCE_24K))
        if done:
            self.push(TurnComplete())

    def hear(self, text: str) -> None:
        self.push(InputText(text))

    def tool(self, name: str, args: dict | None = None) -> None:
        self._ids += 1
        self.push(ToolCall(f"call-{self._ids}", name, args or {}))

    async def events(self) -> AsyncIterator[LiveEvent]:
        while True:
            ev = await self._queue.get()
            if isinstance(ev, BaseException):
                raise ev
            yield ev


class FakeLiveBackend:
    """`brain_factory()` returns a brain per session (None = test-driven)."""

    name = "scripted"

    def __init__(self, brain_factory: Callable[[], Any] | None = None,
                 fail_times: int = 0) -> None:
        self._brain_factory = brain_factory
        self.fail_times = fail_times
        self.connects = 0
        self.sessions: list[FakeLiveSession] = []
        self.instructions: list[str] = []

    @asynccontextmanager
    async def connect(self, system_instruction: str, tools: list[dict],
                      resumption_handle: str | None = None, options: dict | None = None):
        self.connects += 1
        self.instructions.append(system_instruction)
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ConnectionError("scripted live failure")
        session = FakeLiveSession(self._brain_factory() if self._brain_factory else None)
        self.sessions.append(session)
        yield session


# ---------------------------------------------------------------------------
# Offline demo agent
# ---------------------------------------------------------------------------
_GREETING = {
    "ta": "Vanakkam! Endha machine la problem? Machine number um problem um sollunga.",
    "hi": "Namaste! Kaunsi machine mein problem hai? Machine number aur problem batayein.",
    "en": "Hello! Which machine has a problem? Tell me the machine number and the fault.",
    "te": "Namaskaram! Ye machine lo problem undi? Machine number, problem cheppandi.",
    "kn": "Namaskara! Yaava machine alli problem ide? Machine number mattu problem heli.",
    "ml": "Namaskaram! Ethu machine-il aanu problem? Machine number um problem um parayu.",
}
_ASK_CHANGE = {
    "ta": "Enna maathanum? Priority ah, technician ah?",
    "hi": "Kya badalna hai? Priority ya technician?",
    "en": "What should I change? Priority or technician?",
    "te": "Emi maarchali? Priority aa, technician aa?",
    "kn": "Enu badalisabeku? Priority na, technician na?",
    "ml": "Enthu maattanam? Priority aano, technician aano?",
}
_CORRECTION_HINT = re.compile(
    r"\b(high|medium|low|priority|assign|murugan|saravanan|lakshmi|arun|technician)\b",
    re.IGNORECASE,
)
_CLOSE = re.compile(r"\bclose\s+(?:wo|work\s*order)?\s*#?\s*(\d+)\s*[:,-]?\s*(.+)",
                    re.IGNORECASE)
_MACHINE = re.compile(r"\b(cnc|pump|loom)\s*-?\s*(\d+)\b", re.IGNORECASE)


class DemoBrain:
    """A deterministic agent that follows the same rules as the system prompt."""

    def __init__(self, language: str = "ta") -> None:
        self.language = language
        self.digest: str | None = None
        self.last_text = ""

    def _line(self, table: dict[str, str]) -> str:
        return table.get(self.language, table["en"])

    async def on_text(self, s: FakeLiveSession, text: str) -> None:
        if text.startswith("[SYSTEM ALERT]"):
            s.say(self._line(HAZARD_LINES))
            return
        if text.startswith("[OPERATOR TAPPED YES]"):
            self.digest = None
            m = re.search(r"Result:\s*(.+)$", text)
            s.say(m.group(1) if m else "Seri, file aayiduchu.")
            return
        if text.startswith("[OPERATOR TAPPED CORRECT]"):
            s.say(self._line(_ASK_CHANGE))
            return
        if text.startswith("[SYSTEM]"):
            if "connected" in text:
                s.say(self._line(_GREETING))
            elif "remain" in text:
                s.say("Time mudiya pogudhu. Summary: ellam record aayiduchu.")
            elif "Scope check" in text:
                m = re.search(r"Say exactly, in their language: (.+)$", text)
                s.say(m.group(1) if m else "Naan indha plant machines pathi mattum help panren.")
            return

        self.last_text = text
        close = _CLOSE.search(text)
        if close:
            s.tool("close_work_order", {"wo_id": int(close.group(1)),
                                        "what_worked": close.group(2).strip()})
            return
        low = text.lower()
        machine = _MACHINE.search(text)
        mid = f"{machine.group(1).upper()}-{machine.group(2)}" if machine else ""
        if "status" in low and mid:
            s.tool("machine_status", {"machine_id": mid})
            return
        if "history" in low and mid:
            s.tool("service_history", {"machine_id": mid})
            return
        if self.digest and is_affirmative(text):
            s.tool("confirm_and_commit", {"draft_digest": self.digest, "operator_words": text})
            return
        if self.digest and (is_negative_confirmation(text) or _CORRECTION_HINT.search(text)):
            s.tool("correct_work_order", {"correction_text": text})
            return
        s.tool("diagnose", {"symptom_text": text, **({"machine_id": mid} if mid else {})})

    async def on_tool_response(self, s: FakeLiveSession, name: str, res: dict) -> None:
        if "error" in res:
            if res["error"] == "hazard_active":
                s.say(self._line(HAZARD_LINES))
            else:
                s.say(res.get("instruction", "Sorry, adhu mudiyala."))
            return
        if name == "diagnose":
            status = res.get("status")
            if status == "ok":
                cites = "; ".join(src["citation"] for src in res["sources"][:2])
                fix = res["sources"][0]["fix"]
                stock = res.get("stock") or {}
                spare = (f" {stock['remaining']} spare {stock['name']} stock la irukku."
                         if stock.get("name") and stock.get("remaining") else "")
                s.say(f"{fix}{spare} (Source: {cites})", done=False)
                s.tool("read_back_work_order")
            elif status == "manual_only":
                steps = "; ".join((res.get("maker_manual") or {}).get("steps", [])[:2])
                cite = res["sources"][0]["citation"]
                s.say(f"Plant la idhukku munnaadi fix illa. {cite} padi: {steps}.", done=False)
                s.tool("read_back_work_order")
            elif status == "ambiguous":
                s.say(res["question"])
            elif status == "escalated":
                s.say(self._line(HAZARD_LINES) if res.get("hazard") else res["reply"])
            else:
                s.say("Verified fix kidaikala. Naan guess panna maatten. Supervisor ah koopdalaama?")
            return
        if name in ("read_back_work_order", "correct_work_order"):
            if res.get("status") == "escalated":
                s.say(self._line(HAZARD_LINES))
                return
            self.digest = res["draft_digest"]
            s.say(res["readback_text"])
            return
        if name == "confirm_and_commit":
            self.digest = None
            s.say(res["summary"])
            return
        if name == "machine_status":
            jobs = res.get("open_jobs") or []
            who = f", {jobs[0]['technician']} paakuraanga" if jobs else ""
            s.say(f"{res['machine_id']} ippo {res['state'].replace('_', ' ')}{who}.")
            return
        if name == "service_history":
            items = res.get("history") or []
            if not items:
                s.say("Service history illa.")
            else:
                s.say(" ".join(f"{h['date'][:10]}: {h['fix']}." for h in items[:3]))
            return
        if name == "close_work_order":
            s.say("Nandri! Supervisor approve pannadhum knowledge base la serum.")
            return
        s.say(res.get("instruction", "Seri."))
