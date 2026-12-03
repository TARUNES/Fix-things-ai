"""Per-call state and the read-back gate. Pure logic, no I/O, fully unit-tested.

The gate is enforced here in code. The prompt asks the model to follow the same rules,
but a write is only executed when this module allows it.
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field

PRIORITIES = ("low", "medium", "high", "critical")
_NEGATIVE = re.compile(
    r"\b(no|nope|wait|stop|wrong|not|illa|illai|venam|vendaam|maathu|maatru|correct\s*pannu|"
    r"change)\b|இல்ல|வேண்டாம்", re.IGNORECASE)


class GateRejection(Exception):
    """A write was refused. `instruction` tells the model what to do next."""

    def __init__(self, code: str, instruction: str) -> None:
        super().__init__(code)
        self.code = code
        self.instruction = instruction

    def to_response(self) -> dict:
        return {"error": self.code, "instruction": self.instruction}


@dataclass
class Draft:
    machine_id: str
    machine_name: str
    priority: str
    assignee_id: str
    assignee_name: str
    description: str
    part_id: str = ""
    part_name: str = ""
    qty: int = 1
    part_in_stock: bool | None = None
    est_downtime_min: int | None = None
    version: int = 1

    @property
    def digest(self) -> str:
        raw = "|".join(str(x) for x in (
            self.machine_id, self.priority, self.assignee_id, self.part_id, self.qty,
            self.description, self.version))
        return hashlib.sha1(raw.encode()).hexdigest()[:10]

    def fields(self) -> dict:
        return {"machine": self.machine_name, "priority": self.priority,
                "technician": self.assignee_name,
                "spare": f"{self.part_name} x{self.qty}" if self.part_id else "",
                "spare_in_stock": self.part_in_stock}

    def readback_text(self) -> str:
        parts = [f"Machine {self.machine_name}", f"{self.priority} priority",
                 f"technician {self.assignee_name}"]
        if self.part_id:
            stock = "" if self.part_in_stock else " (stock is short, tell the operator)"
            parts.append(f"reserve {self.part_name} x{self.qty}{stock}")
        return ", ".join(parts)


@dataclass
class CallState:
    session_id: str
    plant: str = ""
    started_at: float = field(default_factory=time.time)
    machine: dict | None = None
    draft: Draft | None = None
    awaiting_readback_turn: bool = False
    readback_spoken: bool = False
    user_input_since_readback: bool = False
    confirmed: bool = False
    confirmed_via: str = ""
    confirmation_log: list[dict] = field(default_factory=list)
    wo_id: str = ""
    spare_result: dict | None = None
    notify_result: dict | None = None
    hazard_active: bool = False
    hazards: list[str] = field(default_factory=list)
    bad_turns: int = 0
    escalations: list[str] = field(default_factory=list)
    last_retrieval_status: str = ""
    resumption_handle: str = ""
    transcript: list[dict] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    actions: list[dict] = field(default_factory=list)
    latencies_ms: list[int] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    ended: bool = False
    outcome: str = ""

    # ---- draft / read-back ----
    def new_draft(self, draft: Draft) -> Draft:
        """Any new or corrected draft invalidates a previous confirmation."""
        previous = self.draft.version if self.draft else 0
        draft.version = previous + 1
        self.draft = draft
        self.confirmed = False
        self.confirmed_via = ""
        self.readback_spoken = False
        self.user_input_since_readback = False
        self.awaiting_readback_turn = True
        return draft

    def on_model_turn_complete(self) -> None:
        if self.awaiting_readback_turn:
            self.awaiting_readback_turn = False
            self.readback_spoken = True
            self.user_input_since_readback = False

    def on_user_input(self) -> None:
        if self.readback_spoken:
            self.user_input_since_readback = True

    def _refuse_if_hazard(self) -> None:
        if self.hazard_active:
            raise GateRejection(
                "hazard_active",
                "A hazard is active and the supervisor has been informed. Do not file or confirm "
                "anything. Tell the operator to stop the machine safely and step away.")

    def confirm(self, digest: str, via: str, operator_words: str = "") -> None:
        self._refuse_if_hazard()
        d = self.draft
        if d is None:
            raise GateRejection("no_draft", "There is no work order draft. Draft it first with "
                                            "draft_work_order, then read it back.")
        if digest != d.digest:
            raise GateRejection("stale_confirmation", "That confirmation is for an older draft. "
                                                      "Read the current work order back again.")
        if not self.readback_spoken:
            raise GateRejection("readback_not_spoken", "Read the work order back to the operator "
                                                       "first and wait for their answer.")
        if via == "voice":
            words = operator_words.strip()
            if not words:
                raise GateRejection("no_operator_words", "Pass what the operator actually said "
                                                         "in operator_words.")
            if _NEGATIVE.search(words):
                raise GateRejection("operator_did_not_agree", "The operator did not agree. Ask "
                                    "what to change, update the draft and read it back again.")
            if not self.user_input_since_readback:
                raise GateRejection("no_operator_reply", "Wait for the operator to answer the "
                                                         "read-back before confirming.")
        self.confirmed, self.confirmed_via = True, via
        self.confirmation_log.append({"ts": time.time(), "draft": d.digest, "via": via,
                                      "words": operator_words[:80]})

    def require_confirmed(self, tool: str, **args) -> Draft:
        """Gate for write tools. Returns the confirmed draft or raises GateRejection."""
        self._refuse_if_hazard()
        d = self.draft
        if d is None or not self.confirmed:
            raise GateRejection(
                "read_back_required",
                "Not confirmed. Read the work order back (draft_work_order), ask for a clear yes, "
                "then call confirm_read_back. Do not tell the operator anything was filed.")
        checks = {"machine_id": d.machine_id, "priority": d.priority,
                  "assignee_id": d.assignee_id, "part_id": d.part_id, "qty": d.qty}
        for key, expected in checks.items():
            if key in args and args[key] not in (None, "") and str(args[key]) != str(expected):
                raise GateRejection(
                    "draft_mismatch",
                    f"{tool} arguments differ from the confirmed work order ({key}). Update the "
                    "draft and read it back again.")
        if tool in ("reserve_spare", "notify_technician") and args.get("wo_id") not in (
                None, "", self.wo_id):
            raise GateRejection("wo_mismatch", "That work order id is not the one created in this "
                                               "call.")
        return d
