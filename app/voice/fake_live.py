"""Scriptable stand-in for Gemini Live.

Used by tests and for credential-free local runs (LIVE_BACKEND=fake). The controller, tool
router and read-back gate are the real ones; only the model is replaced by a script.
A script is an async function written like ordinary code:

    async def script(ctx):
        text = await ctx.user()
        await ctx.say("Vanakkam")
        result = await ctx.tool("resolve_machine", spoken_name="CNC 3")
"""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from app.voice.live import (
    AudioOut,
    InputText,
    Interrupted,
    LiveEvent,
    OutputText,
    ResumptionHandle,
    ToolCall,
    TurnComplete,
    Usage,
)

_END = object()
SILENCE_200MS = b"\x00\x00" * 4800  # 24 kHz mono, 200 ms


class ScriptContext:
    def __init__(self, session: FakeLiveSession) -> None:
        self._s = session

    async def user(self) -> str:
        """Wait for the next message the gateway sends to the model (operator text or system)."""
        return await self._s._inbox.get()

    async def emit(self, ev: LiveEvent) -> None:
        await self._s._out.put(ev)

    async def hear(self, text: str) -> None:
        """Simulate the input transcription of something the operator said aloud."""
        await self.emit(InputText(text))

    async def say(self, text: str, audio_chunks: int = 2) -> None:
        for _ in range(audio_chunks):
            await self.emit(AudioOut(SILENCE_200MS))
        await self.emit(OutputText(text))
        await self.emit(TurnComplete())

    async def interrupted(self) -> None:
        await self.emit(Interrupted())

    async def tool(self, name: str, **args) -> dict:
        call_id = uuid.uuid4().hex[:8]
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._s._waiters[call_id] = fut
        await self.emit(ToolCall(call_id, name, args))
        return await fut


Script = Callable[[ScriptContext], Awaitable[None]]


class FakeLiveSession:
    def __init__(self, script: Script, handle: str | None) -> None:
        self._script = script
        self._out: asyncio.Queue = asyncio.Queue()
        self._inbox: asyncio.Queue[str] = asyncio.Queue()
        self._waiters: dict[str, asyncio.Future] = {}
        self._task: asyncio.Task | None = None
        self.audio_chunks = 0
        self.received_texts: list[str] = []
        self.tool_responses: list[tuple[str, dict]] = []
        self.resumed_with = handle

    async def _run(self) -> None:
        try:
            await self._out.put(ResumptionHandle(f"fake-{uuid.uuid4().hex[:6]}"))
            await self._out.put(Usage(120, 80))
            await self._script(ScriptContext(self))
        except asyncio.CancelledError:
            raise
        except Exception:
            import logging

            logging.getLogger("fixthings.fake_live").exception("script crashed")
        finally:
            await self._out.put(_END)

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass

    async def send_audio(self, pcm16k: bytes) -> None:
        self.audio_chunks += 1

    async def send_text(self, text: str) -> None:
        self.received_texts.append(text)
        await self._inbox.put(text)

    async def send_tool_response(self, call_id: str, name: str, response: dict) -> None:
        self.tool_responses.append((name, response))
        fut = self._waiters.pop(call_id, None)
        if fut and not fut.done():
            fut.set_result(response)

    async def events(self) -> AsyncIterator[LiveEvent]:
        while True:
            ev = await self._out.get()
            if ev is _END:
                return
            yield ev


class FakeLiveBackend:
    def __init__(self, script: Script | None = None) -> None:
        self.script = script or demo_agent
        self.sessions: list[FakeLiveSession] = []

    @asynccontextmanager
    async def connect(self, system_instruction: str, tools: list[dict],
                      resumption_handle: str | None = None, options: dict | None = None):
        session = FakeLiveSession(self.script, resumption_handle)
        session.options = options or {}
        session.system_instruction = system_instruction
        self.sessions.append(session)
        session.start()
        try:
            yield session
        finally:
            await session.close()


# --------------------------------------------------------------------------- demo agent
# Café/kitchen machines, with an optional number (espresso 1/2). Also keeps the old factory
# words so either demo data set works. Matched text is passed to resolve_machine.
_NUM = (r"\d+|one|two|three|onnu|rendu|moonu")
_MACHINE_RE = re.compile(
    r"(printer\s*a|printer|fdm|resin printer|resin|sla printer|filament dryer|dryer|"
    r"espresso machine|espresso|oven|chiller|cnc)"
    rf"(?:\s*-?\s*(?:number\s*)?(?:{_NUM}|a{_NUM}))?", re.I)
_YES_RE = re.compile(r"\b(yes|yeah|yep|ok|okay|aamaam|aamam|aamaa|amam|aama|ama|seri|sari|"
                     r"correct|confirm|go ahead)\b", re.I)
_PRIORITY_RE = re.compile(r"\b(low|medium|high|critical)\b", re.I)


async def demo_agent(ctx: ScriptContext) -> None:
    """A rule-based stand-in that follows the same protocol as the real model.

    It exists so the product can be tried (and tested) without Google credentials. It is not
    a language model: it only understands simple typed phrases such as
    'Espresso machine 1 steam varala'.
    """
    await ctx.user()  # the system greeting request
    await ctx.say("Vanakkam! Entha machine la problem? Machine peyar sollunga.")
    machine_id, machine_name, draft = "", "", None
    while True:
        text = await ctx.user()
        low = text.lower()
        if text.startswith("[SYSTEM ALERT]"):
            await ctx.say("Machine ah udane safe ah stop pannunga, pakkathula irundhu vilagi "
                          "nillunga. Supervisor ku sollitten.")
            continue
        if text.startswith("[SYSTEM"):
            await ctx.say("Seri, thodarlam.")
            continue
        if draft and (text.startswith("[OPERATOR TAPPED YES]") or _YES_RE.search(low)):
            if not text.startswith("[OPERATOR TAPPED YES]"):
                r = await ctx.tool("confirm_read_back", draft_digest=draft["digest"],
                                   operator_words=text)
                if "error" in r:
                    await ctx.say("Confirm panna mudiyala. Marubadi sollunga.")
                    continue
            wo = await ctx.tool("create_work_order", machine_id=machine_id,
                                priority=draft["priority"], assignee_id=draft["assignee"])
            if "error" in wo:
                await ctx.say("Work order create panna mudiyala. Confirm pannunga.")
                continue
            spare_msg = ""
            if draft["part"]:
                sp = await ctx.tool("reserve_spare", part_id=draft["part"], qty=1, wo_id=wo["wo_id"])
                spare_msg = " spare reserved," if sp.get("reserved") else " spare stock illa,"
            n = await ctx.tool("notify_technician", technician_id=draft["assignee"],
                               wo_id=wo["wo_id"])
            told = "technician ku sollitten" if n.get("status") == "sent" else "message anuppa mudiyala"
            await ctx.say(f"{wo['wo_id']} create aachu,{spare_msg} {told}.")
            draft = None
            continue
        if low.startswith("close "):
            wo_id = text.split()[1].upper()
            r = await ctx.tool("close_work_order", wo_id=wo_id, what_worked=text.split(None, 2)[-1])
            await ctx.say("Nandri. Supervisor review pannuvaar." if "error" not in r
                          else "Antha work order kidaikkala.")
            continue
        if any(w in low for w in ("list machine", "what machine", "machines irukku", "enna machine")):
            r = await ctx.tool("list_machines")
            names = ", ".join(x["name"] for x in r["shown"])
            tail = f" innum {r['more']} machine irukku." if r["more"] else ""
            await ctx.say(f"{names}.{tail}")
            continue
        mm = _MACHINE_RE.search(text)
        if mm and any(w in low for w in ("status", "down", "who", "yaaru", "fixing", "repair pannu")):
            res = await ctx.tool("resolve_machine", spoken_name=mm.group(0))
            if res.get("status") == "ok":
                st = await ctx.tool("machine_status", machine_id=res["machine_id"])
                jobs = st.get("open_jobs", [])
                who = f" {jobs[0]['assignee']} paakuraaru." if jobs else ""
                await ctx.say(f"{st['name']} {st['state']}.{who}")
                continue
        if mm and any(w in low for w in ("history", "service", "munnadi", "before")):
            res = await ctx.tool("resolve_machine", spoken_name=mm.group(0))
            if res.get("status") == "ok":
                h = await ctx.tool("service_history", machine_id=res["machine_id"])
                lines = "; ".join(f"{e['date']} {e['what'][:30]}" for e in h["events"])
                await ctx.say(f"{h['name']}: {lines or 'history illa'}.")
                continue
        if draft and (m := _PRIORITY_RE.search(low)):  # correction: restart the read-back
            draft = await _draft(ctx, machine_id, m.group(1).lower(), draft["desc"], draft["part"])
            await ctx.say(f"Seri. {draft['readback']}. Sariya?")
            continue
        m = _MACHINE_RE.search(text)
        if m:
            res = await ctx.tool("resolve_machine", spoken_name=m.group(0))
            if res["status"] == "ambiguous":
                await ctx.say(res["question"])
                continue
            if res["status"] != "ok":
                await ctx.say("Machine kidaikkala. Marubadi sollunga.")
                continue
            machine_id, machine_name = res["machine_id"], res["machine_name"]
        if not machine_id:
            await ctx.say("Entha machine nu sollunga.")
            continue
        found = await ctx.tool("retrieve_knowledge", symptom_text=text, machine_id=machine_id)
        if found.get("status") == "hazard_active":
            await ctx.say("Machine stop pannunga, vilagi nillunga.")
            continue
        if found.get("status") != "ok":
            await ctx.say("Verified fix kidaikkala. Supervisor ku sollattuma?")
            continue
        cites = ", ".join(r["citation"] for r in found["results"][:3])
        stock = [s for s in found.get("spare_stock", []) if s["remaining"] > 0]
        part = stock[0]["part_id"] if stock else ""
        draft = await _draft(ctx, machine_id, "medium", text[:120], part)
        await ctx.say(f"{machine_name}: {cites} la irukku. {draft['readback']}. Sariya?")


async def _draft(ctx: ScriptContext, machine_id: str, priority: str, desc: str, part: str) -> dict:
    r = await ctx.tool("draft_work_order", machine_id=machine_id, priority=priority,
                       description=desc, spare_part_id=part)
    return {"digest": r.get("draft_digest", ""), "readback": r.get("readback_text", ""),
            "priority": priority, "desc": desc, "part": part,
            "assignee": r.get("assignee_id", "")}
