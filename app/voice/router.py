"""Executes the model's tool calls. Every write passes through the read-back gate here."""

from __future__ import annotations

import asyncio
import inspect
import logging
import uuid
from collections.abc import Awaitable, Callable

from app.container import Container
from app.domain.models import PendingNote, now_iso
from app.obs import log_event
from app.tools.lookups import list_machines, machine_status, service_history
from app.tools.machines import resolve_machine
from app.tools.notify import escalate_supervisor, notify_technician
from app.tools.work_orders import (
    UnknownReference,
    create_work_order,
    reserve_spare,
    stock_status,
)
from app.voice.state import PRIORITIES, CallState, Draft, GateRejection

log = logging.getLogger("fixthings.router")

TOOL_TIMEOUT_S = 12.0
WRITE_TOOLS = {"create_work_order", "reserve_spare", "notify_technician"}

Emit = Callable[..., Awaitable[None]]


class ToolRouter:
    def __init__(self, container: Container, state: CallState, emit: Emit) -> None:
        self.c = container
        self.state = state
        self._emit = emit  # emit(kind, **data): fan out to client + console
        self._lock = asyncio.Lock()  # tools run one at a time per call
        self.on_handoff: Callable[[], Awaitable[None]] | None = None

    # ------------------------------------------------------------------ dispatch
    async def dispatch(self, name: str, args: dict) -> dict:
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            return {"error": "unknown_tool", "instruction": f"There is no tool called {name}."}
        accepted = inspect.signature(handler).parameters
        call_args = {k: v for k, v in self._clean(args).items() if k in accepted}
        async with self._lock:
            try:
                result = await asyncio.wait_for(handler(**call_args), TOOL_TIMEOUT_S)
            except GateRejection as rej:
                self.state.actions.append({"tool": name, "status": "rejected", "code": rej.code,
                                           "at": now_iso()})
                await self._emit("action", tool=name, status="rejected", detail=rej.code)
                log_event("gate_rejection", tool=name, code=rej.code,
                          session_id=self.state.session_id)
                return rej.to_response()
            except TimeoutError:
                await self._emit("action", tool=name, status="timeout")
                return {"error": "timeout", "instruction": "That took too long. Tell the operator "
                        "briefly, then retry once or offer to call the supervisor."}
            except UnknownReference as exc:
                return {"error": "not_found", "detail": str(exc),
                        "instruction": "Check the id with the operator or use resolve_machine."}
            except (TypeError, ValueError) as exc:
                return {"error": "bad_arguments", "detail": str(exc)[:160],
                        "instruction": "Fix the arguments and try again."}
            except Exception:
                log.exception("tool %s failed", name)
                return {"error": "tool_failed", "instruction": "That failed. Tell the operator "
                        "and offer to retry or to call the supervisor."}
        if name not in ("report_unintelligible",) and "error" not in result:
            self.state.bad_turns = 0  # the operator was understood
        return result

    @staticmethod
    def _clean(args: dict) -> dict:
        return {k: v for k, v in (args or {}).items() if v is not None}

    async def _io(self, fn, *a, **kw):
        return await asyncio.to_thread(fn, *a, **kw)

    def _record(self, tool: str, status: str, **detail) -> None:
        self.state.actions.append({"tool": tool, "status": status, "at": now_iso(), **detail})

    # ------------------------------------------------------------------ read tools
    async def _tool_resolve_machine(self, spoken_name: str) -> dict:
        machines = await self._io(self.c.store.list, "machines")
        res = resolve_machine(spoken_name, machines)
        out = res.to_dict()
        if res.status == "ok":
            self.state.machine = res.machine
            await self._emit("machine", machine=res.machine["name"], machine_id=res.machine["id"],
                             plant=self.state.plant)
        elif res.status == "ambiguous":
            out["instruction"] = f"Do not guess. Ask the operator: {res.question}"
        else:
            out["instruction"] = "Ask the operator to say the machine name or number again."
        return out

    async def _tool_retrieve_knowledge(self, symptom_text: str, machine_id: str = "",
                                       top_k: int = 5) -> dict:
        if self.state.hazard_active:
            return {"status": "hazard_active", "instruction": (
                "A hazard is active. Do not give repair steps. Tell the operator to stop the "
                "machine safely and step away; the supervisor has been informed.")}
        mid = machine_id or (self.state.machine or {}).get("id", "")
        result = await self._io(self.c.retrieval.retrieve, symptom_text, mid, min(int(top_k), 8))
        self.state.last_retrieval_status = result.status
        out = result.to_dict()
        if result.status != "ok":
            out["instruction"] = ("No verified fix found. Say so plainly, do not suggest a fix, "
                                  "and offer to call the supervisor.")
            self._record("retrieve_knowledge", "no_verified_fix")
            await self._emit("sources", status="no_verified_fix", sources=[])
            return out

        # Only the parts named by the top 2 hits matter for the fix; look them up in parallel
        # so a slow store (Firestore) doesn't add a round-trip per part to the reply.
        part_ids: list[str] = []
        for hit in result.hits[:2]:
            for part in hit.parts:
                if part.lower() not in part_ids:
                    part_ids.append(part.lower())
        infos = await asyncio.gather(
            *(self._io(stock_status, self.c.store, pid) for pid in part_ids))
        stock = [i for i in infos if i]
        out["spare_stock"] = stock
        out["instruction"] = ("Summarise the likely fix in 2-3 short Tanglish sentences and name "
                              "each source using its citation. State stock for the needed spare.")
        sources = [{"citation": h.citation, "source_type": h.source_type,
                    "source_ref": h.source_ref, "snippet": h.snippet, "score": h.score}
                   for h in result.hits]
        for s in sources:
            if s["citation"] not in {x["citation"] for x in self.state.sources}:
                self.state.sources.append(s)
        self._record("retrieve_knowledge", "ok", hits=len(sources))
        await self._emit("sources", status="ok", sources=sources, stock=stock)
        return out

    async def _tool_list_machines(self, query: str = "") -> dict:
        out = await self._io(list_machines, self.c.store, query)
        await self._emit("machine_list", shown=out["shown"], more=out["more"])
        return out

    async def _tool_machine_status(self, machine_id: str = "") -> dict:
        mid = machine_id or (self.state.machine or {}).get("id", "")
        if not mid:
            return {"error": "no_machine", "instruction": "Use resolve_machine first."}
        out = await self._io(machine_status, self.c.store, mid)
        if "error" not in out:
            await self._emit("machine_status", machine_id=mid, name=out["name"], state=out["state"],
                             open_jobs=out["open_jobs"], last_repair=out["last_repair"])
        return out

    async def _tool_service_history(self, machine_id: str = "", limit: int = 3) -> dict:
        mid = machine_id or (self.state.machine or {}).get("id", "")
        if not mid:
            return {"error": "no_machine", "instruction": "Use resolve_machine first."}
        out = await self._io(service_history, self.c.store, mid, min(max(1, int(limit)), 5))
        if "error" not in out:
            await self._emit("service_history", machine_id=mid, name=out["name"],
                             events=out["events"], more=out["more"])
        return out

    # ------------------------------------------------------------------ gate tools
    async def _tool_draft_work_order(self, machine_id: str, priority: str, description: str,
                                     spare_part_id: str = "", qty: int = 1, assignee_id: str = "",
                                     est_downtime_minutes: int | None = None) -> dict:
        priority = priority.lower()
        if priority not in PRIORITIES:
            raise ValueError(f"priority must be one of {PRIORITIES}")
        machine = await self._io(self.c.store.get, "machines", machine_id)
        if not machine:
            raise UnknownReference(f"machine '{machine_id}' not found")
        tech = await self._pick_technician(machine, assignee_id)
        part_name, in_stock = "", None
        if spare_part_id:
            info = await self._io(stock_status, self.c.store, spare_part_id)
            if not info:
                raise UnknownReference(f"part '{spare_part_id}' not found")
            part_name, in_stock = info["name"], info["remaining"] >= max(1, qty)
        draft = self.state.new_draft(Draft(
            machine_id=machine["id"], machine_name=machine["name"], priority=priority,
            assignee_id=tech["id"], assignee_name=tech["name"], description=description[:300],
            part_id=spare_part_id, part_name=part_name, qty=max(1, qty), part_in_stock=in_stock,
            est_downtime_min=est_downtime_minutes))
        self.state.machine = machine
        await self._emit("readback", digest=draft.digest, fields=draft.fields(),
                         text=draft.readback_text())
        out = {"draft_digest": draft.digest, "readback_text": draft.readback_text(),
               "spare_in_stock": in_stock, "assignee_id": draft.assignee_id,
               "instruction": ("Read this back to the operator in Tanglish, then ask clearly "
                               "whether to go ahead. Do not file anything yet.")}
        limit = (self.c.runtime())["downtime_escalation_minutes"]
        if est_downtime_minutes and est_downtime_minutes > limit:
            esc = await self.escalate(f"Estimated downtime {est_downtime_minutes} min exceeds "
                                      f"{limit} min on {machine['name']}", "high", machine["id"],
                                      dedupe="downtime")
            out["escalated"] = esc
            out["instruction"] += (" Downtime is long, so the supervisor has been informed; "
                                   "tell the operator.")
        return out

    async def _pick_technician(self, machine: dict, assignee_id: str) -> dict:
        techs = await self._io(self.c.store.list, "technicians")
        if assignee_id:
            tech = next((t for t in techs if t["id"] == assignee_id), None)
            if not tech:
                raise UnknownReference(f"technician '{assignee_id}' not found")
            return tech
        on_shift = [t for t in techs if t.get("on_shift", True)]
        skilled = [t for t in on_shift if machine.get("type") in t.get("skills", [])]
        pool = skilled or on_shift
        if not pool:
            raise UnknownReference("no technician is on shift")
        return sorted(pool, key=lambda t: t["name"])[0]

    async def _tool_confirm_read_back(self, draft_digest: str, operator_words: str = "") -> dict:
        self.state.confirm(draft_digest, "voice", operator_words)
        self._record("confirm_read_back", "confirmed", via="voice", words=operator_words[:80])
        await self._emit("action", tool="confirm_read_back", status="confirmed", detail="voice")
        await self._emit("readback_confirmed", via="voice")
        return {"confirmed": True, "instruction": "Now call create_work_order, then reserve_spare "
                "if the draft has a spare, then notify_technician."}

    def confirm_by_button(self, digest: str) -> None:
        self.state.confirm(digest, "button")
        self._record("confirm_read_back", "confirmed", via="button")

    # ------------------------------------------------------------------ write tools
    async def _tool_create_work_order(self, machine_id: str = "", priority: str = "",
                                      assignee_id: str = "") -> dict:
        d = self.state.require_confirmed("create_work_order", machine_id=machine_id,
                                         priority=priority, assignee_id=assignee_id)
        wo = await self._io(
            create_work_order, self.c.store, machine_id=d.machine_id, priority=d.priority,
            assignee=d.assignee_id, description=d.description,
            idempotency_key=f"{self.state.session_id}:{d.digest}",
            session_id=self.state.session_id, spare_part_id=d.part_id,
            est_downtime_min=d.est_downtime_min, number_start=self.c.settings.wo_number_start)
        self.state.wo_id = wo["id"]
        self._record("create_work_order", "created", wo_id=wo["id"], duplicate=wo["duplicate"])
        await self._emit("action", tool="create_work_order", status="created", detail=wo["id"],
                         wo_id=wo["id"])
        return {"wo_id": wo["id"], "status": "created",
                "instruction": "Continue with reserve_spare (if a spare) and notify_technician."}

    async def _tool_reserve_spare(self, part_id: str, qty: int, wo_id: str) -> dict:
        d = self.state.require_confirmed("reserve_spare", part_id=part_id, qty=qty, wo_id=wo_id)
        if not d.part_id:
            raise ValueError("this work order has no spare part")
        res = await self._io(reserve_spare, self.c.store, part_id=d.part_id, qty=d.qty,
                             wo_id=self.state.wo_id)
        self.state.spare_result = res
        status = "reserved" if res["reserved"] else "out_of_stock"
        self._record("reserve_spare", status, part=res["name"], remaining=res["remaining"])
        await self._emit("action", tool="reserve_spare", status=status, detail=res["name"],
                         remaining=res["remaining"])
        res["instruction"] = ("Tell the operator the spare is reserved." if res["reserved"] else
                              "Tell the operator plainly that the spare is out of stock; the work "
                              "order is still filed. Continue with notify_technician.")
        return res

    async def _tool_notify_technician(self, technician_id: str, wo_id: str) -> dict:
        d = self.state.require_confirmed("notify_technician", assignee_id=technician_id,
                                         wo_id=wo_id)
        res = await notify_technician(
            self.c.store, self.c.messenger, self.c.settings, technician_id=d.assignee_id,
            wo_id=self.state.wo_id, summary=d.description)
        self.state.notify_result = res
        self._record("notify_technician", res["status"], technician=res.get("technician", ""))
        await self._emit("action", tool="notify_technician", status=res["status"],
                         detail=res.get("technician", ""))
        if res["status"] != "sent":
            res["instruction"] = ("The message could not be sent. Tell the operator honestly and "
                                  "offer to call the supervisor so the technician is informed.")
        else:
            res["instruction"] = ("Now say in one sentence: the work order id, spare status and "
                                  f"that {res['technician']} has been informed.")
        return res

    # ------------------------------------------------------------------ safety
    async def escalate(self, reason: str, severity: str, machine_id: str = "",
                       dedupe: str = "") -> dict:
        mid = machine_id or (self.state.machine or {}).get("id", "")
        runtime = self.c.runtime()
        settings = self.c.settings.model_copy(
            update={"supervisor_contact": runtime["supervisor_contact"]})
        res = await escalate_supervisor(
            self.c.store, self.c.messenger, settings, self.c.bus, reason=reason, machine_id=mid,
            severity=severity, session_id=self.state.session_id,
            dedupe_key=f"{self.state.session_id}:{dedupe}" if dedupe else "")
        if res["ticket"] not in self.state.escalations:
            self.state.escalations.append(res["ticket"])
        self._record("escalate_supervisor", "notified" if res["notified"] else "ticket_only",
                     ticket=res["ticket"], reason=reason[:120])
        await self._emit("escalation_status", ticket=res["ticket"], notified=res["notified"],
                         reason=reason, severity=severity)
        return res

    async def _tool_escalate_supervisor(self, reason: str, severity: str = "high",
                                        machine_id: str = "") -> dict:
        res = await self.escalate(reason, severity, machine_id,
                                  dedupe="hazard" if self.state.hazard_active else "")
        res["instruction"] = ("Tell the operator the supervisor has been informed"
                              if res["notified"] else
                              "The supervisor message could not be delivered; tell the operator "
                              "and ask them to inform the supervisor in person")
        if self.state.hazard_active:
            res["instruction"] += ". Tell them to stop the machine safely and step away."
        return res

    async def _tool_report_unintelligible(self) -> dict:
        self.state.bad_turns += 1
        limit = self.c.runtime()["unintelligible_limit"]
        if self.state.bad_turns >= limit:
            if self.on_handoff:
                await self.on_handoff()
            return {"handoff": True, "instruction": (
                "Say you are having trouble hearing because of the noise and offer to connect "
                "the supervisor. If the operator agrees, call escalate_supervisor.")}
        return {"handoff": False, "instruction": "Ask the operator to repeat, a little slower."}

    # ------------------------------------------------------------------ learning loop
    async def _tool_close_work_order(self, wo_id: str, what_worked: str) -> dict:
        wo = await self._io(self.c.store.get, "work_orders", wo_id)
        if not wo:
            raise UnknownReference(f"work order '{wo_id}' not found")
        if not what_worked.strip():
            raise ValueError("what_worked is empty")
        note = PendingNote(id=uuid.uuid4().hex[:10], draft_text=what_worked.strip()[:800],
                           work_order_id=wo_id, machine_id=wo["machine_id"],
                           session_id=self.state.session_id)
        await self._io(self.c.store.put, "pending_notes", note.id, note.to_doc())
        await self._io(self.c.store.update, "work_orders", wo_id,
                       lambda d: {**d, "status": "pending_review", "updated_at": now_iso()})
        self._record("close_work_order", "note_drafted", wo_id=wo_id)
        await self._emit("action", tool="close_work_order", status="note_drafted", detail=wo_id)
        await self._emit("approval_pending", note_id=note.id, wo_id=wo_id)
        return {"status": "note_drafted", "instruction": "Thank the operator and say a supervisor "
                "will review the note before it is added to the knowledge base."}
