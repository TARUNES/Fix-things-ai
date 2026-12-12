"""Tool execution for the live agent. Every tool calls app.service.

Tools run one at a time per call with a timeout. A GateRejection becomes
{"error", "instruction"} so the model knows what to do next; it is never
turned into a success.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from .. import service
from ..gate import GateRejection

log = logging.getLogger("shopfloor.voice.router")

TOOL_TIMEOUT_S = 12.0
UNINTELLIGIBLE_LIMIT = 2

Emit = Callable[..., Awaitable[None]]


def _citation(source: str) -> str:
    """'Past ticket 2026-03-12 (CNC-3)' -> '12 March ticket (CNC-3)' for natural speech."""
    import re
    from datetime import date

    m = re.match(r"Past ticket (\d{4})-(\d{2})-(\d{2}) \(([^)]+)\)", source)
    if m:
        d = date(int(m[1]), int(m[2]), int(m[3]))
        return f"{d.day} {d.strftime('%B')} ticket ({m[4]})"
    return source


def _manual_brief(manual: dict | None) -> dict | None:
    """The few facts the voice model needs from the manual card; keeps the turn short."""
    if not manual:
        return None
    g = manual.get("guide") or {}
    return {
        "model": manual.get("model"),
        "citation": f"{g.get('doc_title')} page {g.get('label')}" if g else None,
        "steps": [f"{s['text']} (page {s['label']})" for s in manual.get("steps", [])[:4]],
        "faq": [f"{f['q']} {f['a']}" for f in manual.get("faq", [])[:2]],
        "previous_fixes": [f"{f['date']} {f['machine_id']}: {f['fix']}"
                           for f in manual.get("past_fixes", [])[:2]],
    }


class CallState:
    """Per-call facts the router and controller share."""

    def __init__(self, sid: str, language: str, machine_id: str | None = None) -> None:
        self.sid = sid
        self.language = language
        self.machine_id = machine_id
        self.draft_digest: str | None = None
        self.readback_pending = False
        self.hazard_active = False
        self.last_wo_id: int | None = None
        self.bad_turns = 0
        self.actions: list[dict] = []
        self.sources: list[dict] = []
        self.outcome = "abandoned"


class VoiceRouter:
    def __init__(self, state: CallState, emit: Emit) -> None:
        self.state = state
        self._emit = emit
        self._lock = asyncio.Lock()
        self.on_handoff: Callable[[], Awaitable[None]] | None = None

    async def dispatch(self, name: str, args: dict | None) -> dict:
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            return {"error": "unknown_tool", "instruction": f"There is no tool called {name}."}
        accepted = inspect.signature(handler).parameters
        call_args = {k: v for k, v in (args or {}).items() if v is not None and k in accepted}
        async with self._lock:
            try:
                result = await asyncio.wait_for(handler(**call_args), TOOL_TIMEOUT_S)
            except GateRejection as rej:
                self.state.actions.append({"tool": name, "status": "rejected", "code": rej.code})
                await self._emit("action", tool=name, status="rejected", detail=rej.code)
                if rej.code == "hazard_active":
                    self.state.hazard_active = True
                return rej.to_response()
            except asyncio.TimeoutError:
                await self._emit("action", tool=name, status="timeout")
                return {"error": "timeout", "instruction": "That took too long. Say so briefly, "
                        "retry once or offer to call the supervisor."}
            except (TypeError, ValueError) as exc:
                log.warning("tool %s bad arguments: %s", name, exc)
                return {"error": "bad_arguments", "detail": str(exc)[:160],
                        "instruction": "Fix the arguments and try again."}
            except Exception:
                log.exception("tool %s failed", name)
                return {"error": "tool_failed", "instruction": "That failed. Tell the operator "
                        "and offer to retry or to call the supervisor."}
        if name != "report_unintelligible" and "error" not in result:
            self.state.bad_turns = 0
        return result

    @staticmethod
    async def _io(fn: Callable[..., Any], *a: Any, **kw: Any) -> Any:
        return await asyncio.to_thread(fn, *a, **kw)

    # ------------------------------------------------------------------ lookups
    async def _tool_resolve_machine(self, spoken_name: str) -> dict:
        res = await self._io(service.resolve_machine, spoken_name)
        if res["status"] == "ok":
            self.state.machine_id = res["machine_id"]
            await self._emit("machine", machine_id=res["machine_id"],
                             machine=res["machine_name"])
        else:
            res["instruction"] = f"Do not guess. Ask the operator: {res['question']}"
        return res

    async def _tool_machine_status(self, machine_id: str) -> dict:
        res = await self._io(service.machine_status, machine_id.upper())
        await self._emit("machine_status", **res)
        return res

    async def _tool_service_history(self, machine_id: str, limit: int = 3) -> dict:
        res = await self._io(service.service_history, machine_id.upper(), limit)
        await self._emit("service_history", **res)
        return res

    # ------------------------------------------------------------------ diagnosis
    async def _tool_diagnose(self, symptom_text: str, machine_id: str = "") -> dict:
        mid = (machine_id or self.state.machine_id or "").upper() or None
        res = await self._io(service.diagnose, transcript=symptom_text, confidence=1.0,
                             session_id=self.state.sid, machine_id=mid,
                             language=self.state.language, channel="live")
        action = res["action"]
        if action == "escalate":
            hazard = bool(res["intent"].get("danger"))
            self.state.hazard_active = self.state.hazard_active or hazard
            self.state.outcome = "escalated"
            ticket = (res.get("escalation") or {}).get("id")
            await self._emit("escalation_status", ticket=ticket, reasons=res["reasons"],
                             severity="critical" if hazard else "high")
            if hazard:
                await self._emit("hazard", active=True, hazards=res["reasons"],
                                 escalation=ticket)
                instruction = ("Tell the operator in ONE sentence to stop the machine safely "
                               "and step away; the supervisor has been alerted. Give no "
                               "repair steps.")
            else:
                instruction = ("This machine has been down too long, so a supervisor has been "
                               "alerted. Tell the operator that in one sentence; nothing was "
                               "filed automatically.")
            return {"status": "escalated", "hazard": hazard, "reasons": res["reasons"],
                    "reply": res["reply"], "instruction": instruction}
        if action == "clarify":
            return {"status": "ambiguous", "question": res["question"],
                    "candidates": [c["id"] for c in res["candidates"]],
                    "instruction": f"Do not guess. Ask exactly: {res['question']}"}
        if action == "none":
            self.state.outcome = "no_verified_fix"
            await self._emit("sources", status="no_verified_fix", sources=[])
            return {"status": "no_verified_fix",
                    "instruction": "Say plainly there is no verified fix, do not suggest one, "
                                   "and offer to call the supervisor."}
        sources = [{"citation": _citation(s["source"]), "fix": s["fix"],
                    "manual_page": s.get("manual_page"), "kind": s["kind"]}
                   for s in res["sources"]]
        self.state.sources = sources
        draft = res["suggested_draft"]
        self.state.machine_id = draft["machine_id"]
        await self._emit("machine", machine_id=draft["machine_id"], machine=draft["machine_id"])
        await self._emit("sources", status="ok", sources=sources, stock=res.get("stock"))
        manual = res.get("manual")
        if manual:
            await self._emit("manual", manual=manual)
        out = {"status": "ok", "sources": sources, "stock": res.get("stock"),
               "draft": {k: draft[k] for k in ("machine_id", "symptom", "priority",
                                               "technician", "part_name")},
               "maker_manual": _manual_brief(manual),
               "instruction": "Tell the likely fix in 2-3 short sentences in the operator's "
                              "language, naming each citation exactly and the spare stock. "
                              "If maker_manual has steps, add its first step with its page. "
                              "If previous_fixes is not empty, say in one line how it was "
                              "fixed before. Then call read_back_work_order."}
        if res.get("source_scope") == "manual_only":
            out["status"] = "manual_only"
            out["instruction"] = (
                "This plant has no past fix for this fault, but the maker's manual covers it. "
                "Say that in one short sentence, then give the maker_manual steps (2-3 short "
                "sentences, in the operator's language), naming the citation exactly. Say the "
                "page is on their screen. Then call read_back_work_order so a technician can be "
                "sent.")
        return out

    async def _readback_event(self, res: dict) -> dict:
        self.state.draft_digest = res["digest"]
        self.state.readback_pending = True
        d = res["draft"]
        fields = {"machine": d["machine_id"], "symptom": d["symptom"],
                  "priority": d["priority"], "technician": d.get("technician") or "",
                  "spare": d.get("part_name") or "", "manual_page": d.get("manual_page")}
        await self._emit("readback", digest=res["digest"], version=res["version"],
                         fields=fields, text=res["read_back"])
        return {"draft_digest": res["digest"], "version": res["version"],
                "readback_text": res["read_back"],
                "instruction": "Read this back in the operator's language, ask whether to go "
                               "ahead, then stop and wait. Do not file anything yet."}

    async def _tool_read_back_work_order(self) -> dict:
        res = await self._io(service.issue_readback, self.state.sid, spoken=False)
        return await self._readback_event(res)

    async def _tool_correct_work_order(self, correction_text: str) -> dict:
        res = await self._io(service.correct, self.state.sid, correction_text, spoken=False)
        if res["action"] == "escalate":
            self.state.hazard_active = True
            self.state.outcome = "escalated"
            await self._emit("hazard", active=True, hazards=res["reasons"],
                             escalation=(res.get("escalation") or {}).get("id"))
            return {"status": "escalated", "instruction": "Tell the operator to stop the "
                    "machine safely and step away. Give no repair steps."}
        return await self._readback_event(res)

    # ------------------------------------------------------------------ the write
    async def commit(self, digest: str | None, *, via: str, operator_words: str = "") -> dict:
        res = await self._io(service.confirm_and_commit, self.state.sid, digest, via=via,
                             operator_words=operator_words, channel="live")
        self.state.draft_digest = None
        self.state.readback_pending = False
        self.state.last_wo_id = res["work_order"]["id"]
        self.state.outcome = "completed"
        self.state.actions.extend(res["actions"])
        await self._emit("readback_confirmed", via=via)
        for act in res["actions"]:
            await self._emit("action", tool=act["step"], status=act["status"], detail=act["label"],
                             wo_id=res["work_order"]["id"])
        return res

    async def _tool_confirm_and_commit(self, draft_digest: str, operator_words: str = "") -> dict:
        res = await self.commit(draft_digest, via="voice", operator_words=operator_words)
        return {"status": "filed", "work_order_id": res["work_order"]["id"],
                "spare_reserved": bool(res["reservation"]),
                "technician_notified": bool(res["notification"]),
                "summary": res["reply"],
                "instruction": "Tell the operator in one sentence: the work order number, "
                               "whether the spare is reserved and who was messaged."}

    # ------------------------------------------------------------------ safety
    async def _tool_escalate_supervisor(self, reason: str, severity: str = "high",
                                        machine_id: str = "") -> dict:
        esc = await self._io(service.escalate, self.state.sid, reason, severity,
                             (machine_id or self.state.machine_id or "").upper() or None)
        self.state.outcome = "escalated"
        await self._emit("escalation_status", ticket=esc["id"], reasons=[reason],
                         severity=severity)
        if severity == "critical":
            self.state.hazard_active = True
            await self._emit("hazard", active=True, hazards=[reason], escalation=esc["id"])
        return {"ticket": esc["id"], "notified": True,
                "instruction": "Tell the operator the supervisor has been informed."
                + (" Tell them to stop the machine safely and step away." if severity ==
                   "critical" else "")}

    async def _tool_report_unintelligible(self) -> dict:
        self.state.bad_turns += 1
        if self.state.bad_turns >= UNINTELLIGIBLE_LIMIT:
            if self.on_handoff:
                await self.on_handoff()
            return {"handoff": True, "instruction": "Say it is hard to hear because of the "
                    "noise and offer to connect the supervisor."}
        return {"handoff": False, "instruction": "Ask the operator to repeat, a little slower."}

    # ------------------------------------------------------------------ learning
    async def _tool_close_work_order(self, wo_id: int, what_worked: str) -> dict:
        res = await self._io(service.close_work_order, int(wo_id), what_worked)
        await self._emit("approval_pending", knowledge_id=res["knowledge_id"], wo_id=int(wo_id))
        await self._emit("action", tool="close_work_order", status="resolved",
                         detail=f"WO {wo_id} resolved")
        return {"status": "resolved", "knowledge_id": res["knowledge_id"],
                "instruction": "Thank the operator; a supervisor will review the note before "
                               "it joins the knowledge base."}
