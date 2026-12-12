"""Pure, server-side gate for work-order writes.

The browser and the model are never trusted to decide whether a write is
allowed.  A draft must have been read back, the operator must confirm that
exact version, and no hazard may be active.  Any correction invalidates the
previous confirmation.

Voice evidence (live calls): a read-back only counts as *spoken* once the
model has finished the turn that delivered it, and a voice "yes" only counts
if the operator said something after that. This stops a model from reading
back and confirming in the same breath.
"""
from __future__ import annotations

import hmac
import re
from dataclasses import dataclass, field

from .languages import is_negative_confirmation


class GateRejection(Exception):
    """A write was refused.  The instruction is safe to show to the operator."""

    def __init__(self, code: str, instruction: str, status_code: int = 409) -> None:
        super().__init__(code)
        self.code = code
        self.instruction = instruction
        self.status_code = status_code

    def to_response(self) -> dict:
        return {"error": self.code, "instruction": self.instruction}


_NEGATIVE = re.compile(
    r"\b(no|nope|wait|stop|wrong|not|illa|illai|venam|vendaam|maathu|maatru|"
    r"change|correct\s*pannu)\b|இல்ல|வேண்டாம்",
    re.IGNORECASE,
)


def _is_negative(words: str) -> bool:
    return bool(_NEGATIVE.search(words)) or is_negative_confirmation(words)


@dataclass
class WriteGate:
    readback_issued: bool = False
    readback_spoken: bool = False
    operator_replied_since_readback: bool = False
    operator_confirmed: bool = False
    confirmation_digest: str | None = None
    hazard_active: bool = False
    hazard_reasons: list[str] = field(default_factory=list)
    confirmation_log: list[dict] = field(default_factory=list)

    # -- read-back lifecycle ---------------------------------------------------
    def issue_readback(self, draft, *, spoken: bool = False) -> str:
        """Mark this exact draft version as read back.

        `spoken=True` is used by the HTTP/UI path, where the read-back is shown
        and spoken by the browser in the same response. Live calls pass False
        and call mark_readback_spoken() when the model's turn completes.
        """
        self.readback_issued = True
        self.readback_spoken = spoken
        self.operator_replied_since_readback = False
        self.operator_confirmed = False
        self.confirmation_digest = None
        return draft.digest

    def mark_readback_spoken(self) -> bool:
        """The model finished speaking the pending read-back."""
        if self.readback_issued and not self.readback_spoken:
            self.readback_spoken = True
            self.operator_replied_since_readback = False
            return True
        return False

    def mark_operator_input(self) -> bool:
        """The operator said or typed something after the spoken read-back."""
        if self.readback_issued and self.readback_spoken:
            self.operator_replied_since_readback = True
            return True
        return False

    def reset_for_correction(self) -> None:
        """A changed draft needs a fresh read-back and confirmation."""
        self.readback_issued = False
        self.readback_spoken = False
        self.operator_replied_since_readback = False
        self.operator_confirmed = False
        self.confirmation_digest = None

    def latch_hazard(self, reasons: list[str]) -> None:
        """Hazards latch: a later harmless sentence cannot re-enable writes."""
        self.hazard_active = True
        self.hazard_reasons = list(dict.fromkeys([*self.hazard_reasons, *reasons]))
        self.operator_confirmed = False

    # -- confirmation ------------------------------------------------------------
    def confirm(self, draft, digest: str | None, *, via: str = "button",
                operator_words: str = "") -> str:
        self.require_writable(draft, digest)
        if not self.readback_spoken:
            raise GateRejection(
                "readback_not_spoken",
                "Read the current work order back to the operator first and wait "
                "for their answer.",
            )
        if via == "voice":
            words = operator_words.strip()
            if not words:
                raise GateRejection(
                    "no_operator_words",
                    "Wait for the operator's actual answer before confirming.",
                )
            if _is_negative(words):
                raise GateRejection(
                    "operator_did_not_agree",
                    "The operator did not agree. Ask what to change and read "
                    "the corrected draft back again.",
                )
            if not self.operator_replied_since_readback:
                raise GateRejection(
                    "no_operator_reply",
                    "Wait for the operator to answer the read-back before confirming.",
                )
        self.operator_confirmed = True
        self.confirmation_digest = digest
        self.confirmation_log.append(
            {"draft": draft.digest, "version": draft.version, "via": via,
             "words": operator_words[:80]}
        )
        return draft.digest

    def to_dict(self) -> dict:
        return {
            "readback_issued": self.readback_issued,
            "readback_spoken": self.readback_spoken,
            "operator_replied_since_readback": self.operator_replied_since_readback,
            "operator_confirmed": self.operator_confirmed,
            "confirmation_digest": self.confirmation_digest,
            "hazard_active": self.hazard_active,
            "hazard_reasons": self.hazard_reasons,
            "confirmation_log": self.confirmation_log,
        }

    @classmethod
    def from_dict(cls, data: dict) -> WriteGate:
        issued = bool(data.get("readback_issued"))
        return cls(
            readback_issued=issued,
            # Sessions saved before this field existed came from the HTTP UI,
            # where the read-back is always displayed and spoken.
            readback_spoken=bool(data.get("readback_spoken", issued)),
            operator_replied_since_readback=bool(
                data.get("operator_replied_since_readback")),
            operator_confirmed=bool(data.get("operator_confirmed")),
            confirmation_digest=data.get("confirmation_digest"),
            hazard_active=bool(data.get("hazard_active")),
            hazard_reasons=list(data.get("hazard_reasons") or []),
            confirmation_log=list(data.get("confirmation_log") or []),
        )

    def require_writable(self, draft, digest: str | None) -> None:
        if self.hazard_active:
            raise GateRejection(
                "hazard_active",
                "A safety hazard is active and the supervisor has been alerted. "
                "Stop the machine safely. No work order can be filed in this session.",
            )
        if not self.readback_issued:
            raise GateRejection(
                "readback_required",
                "Read the current work order back and wait for the operator's confirmation.",
            )
        if not digest:
            raise GateRejection(
                "readback_required",
                "Confirmation must include the digest of the read-back that was shown.",
            )
        if not hmac.compare_digest(str(digest), draft.digest):
            raise GateRejection(
                "stale_confirmation",
                "That confirmation belongs to an older draft. Read the current work order "
                "back again before filing.",
            )

    def require_matching_fields(self, draft, **fields) -> None:
        """Reject write arguments that differ from the confirmed draft."""
        expected = {
            "machine_id": draft.machine_id,
            "priority": draft.priority,
            "part_sku": draft.part_sku,
        }
        for key, wanted in expected.items():
            supplied = fields.get(key)
            if supplied not in (None, "") and str(supplied) != str(wanted):
                raise GateRejection(
                    "draft_mismatch",
                    f"The {key} differs from the confirmed work order. Correct the draft "
                    "and read it back again.",
                )
