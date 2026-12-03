"""Gateway-side hazard detection on the operator's transcript (English, Tanglish, Tamil script).

This is the second line of defence: the model is also instructed to escalate, but a miss by
either side is caught by the other. False positives are acceptable; misses are not.
"""

from __future__ import annotations

import re

_PATTERNS: list[tuple[str, str]] = [
    ("spark", r"\bspark(s|ing|ed)?\b|\btheepori\b|\bthee\s*pori\b|தீப்பொறி"),
    ("smoke", r"\bsmok(e|es|ing|ed)\b|\bpugai\b|புகை"),
    ("fire", r"\bfire\b|\bflame(s)?\b|\bthee\s*(pidi|pattu|eriyudhu)\w*|\bthee\b|தீப்பிடி|நெருப்பு|\bneruppu\b"),
    ("burning smell", r"\bburn(t|ing)?\s+(smell|odou?r)\b|\bsmell\s+of\s+burn\w*|"
                      r"\b(karugal|karugura|eriyura|eriyum)\s+(vaasam|vaasanai|smell)\b|"
                      r"\bburning\b|எரியும் வாசனை|கருகிய"),
    ("hot oil", r"\bhot\s+oil\b|\boil\s+(is\s+)?(spray|spurt)\w*|\bsoodana\s+(ennai|oil)\b|"
                r"\bsudu\s+(ennai|oil)\b|\boil\s+(sudu|soodu)\b"),
    ("electric shock", r"\b(electric(al)?\s+)?shock(ed|ing)?\b|\bcurrent\s+(adikk?u\w*|shock)\b|"
                       r"\bmin\s*kasivu\b|மின்சாரம் தாக்"),
]
_COMPILED = [(name, re.compile(rx, re.IGNORECASE)) for name, rx in _PATTERNS]


def detect_hazards(text: str) -> list[str]:
    """Return the names of hazards mentioned in `text` (empty list if none)."""
    if not text:
        return []
    return [name for name, rx in _COMPILED if rx.search(text)]
