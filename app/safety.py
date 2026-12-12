"""SafetyGuard: decide when to escalate to a human supervisor.

Escalates when the operator reports a hazard (sparks/smoke/fire/hot-oil/shock)
OR when the machine has been down longer than DOWN_TOO_LONG_MINUTES. On
escalation we do NOT auto-file a work order; a supervisor is flagged instead.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime

from .intent import Intent


def _down_limit() -> int:
    try:
        return int(os.environ.get("DOWN_TOO_LONG_MINUTES", "120"))
    except ValueError:
        return 120


@dataclass
class SafetyVerdict:
    escalate: bool
    reasons: list[str]


def assess(intent: Intent, machine: dict | None, now: datetime | None = None) -> SafetyVerdict:
    reasons: list[str] = []

    if intent.danger:
        reasons.append("Hazard reported: " + ", ".join(sorted(set(intent.danger))))

    if machine and machine.get("down_since"):
        now = now or datetime.now()
        try:
            down_since = datetime.fromisoformat(machine["down_since"])
            minutes = (now - down_since).total_seconds() / 60.0
            if minutes >= _down_limit():
                reasons.append(
                    f"{machine['id']} down {int(minutes)} min "
                    f"(limit {_down_limit()} min)"
                )
        except ValueError:
            pass

    return SafetyVerdict(escalate=bool(reasons), reasons=reasons)
