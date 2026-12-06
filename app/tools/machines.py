"""Spoken machine-name resolution. Never guesses: close calls return an ambiguity result."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz

# Tamil number words as they appear in Tanglish speech transcripts.
_NUMBER_WORDS = {
    "onnu": "1", "ondru": "1", "one": "1",
    "rendu": "2", "irandu": "2", "two": "2",
    "moonu": "3", "munu": "3", "three": "3", "thri": "3",
    "naalu": "4", "nalu": "4", "four": "4",
    "anju": "5", "ainthu": "5", "five": "5",
    "aaru": "6", "six": "6",
    "yezhu": "7", "ezhu": "7", "seven": "7",
    "ettu": "8", "eight": "8",
    "onbadhu": "9", "ombodhu": "9", "nine": "9",
    "pathu": "10", "ten": "10",
}
# Spoken forms of letter groups.
_PHONETIC = [
    (r"\bsee\s*yen\b|\b(?:c|see|si)\s*(?:n|en|and)\s*(?:c|see|si)\b|\bc\s*n\s*c\b|\bcnc\b", "cnc"),
    (r"\bhydraulic\b|\bhyd\b", "hyd"),
    (r"\bloom\b|\blum\b", "loom"),
]

MIN_SCORE = 72.0
AMBIGUITY_MARGIN = 8.0


def normalize(text: str) -> str:
    t = text.lower()
    t = re.sub(r"[^\w\s]", " ", t)
    for pattern, repl in _PHONETIC:
        t = re.sub(pattern, f" {repl} ", t)
    tokens = [_NUMBER_WORDS.get(tok, tok) for tok in t.split()]
    # drop Tanglish question/filler suffixes: "CNC 3 ah" -> "cnc 3"
    tokens = [tok for tok in tokens if tok not in {"ah", "la", "le", "oda", "machine", "the"}]
    return "".join(tokens)


@dataclass
class Resolution:
    status: str  # "ok" | "ambiguous" | "not_found"
    machine: dict | None = None
    candidates: list[dict] = field(default_factory=list)
    question: str = ""

    def to_dict(self) -> dict:
        d: dict = {"status": self.status}
        if self.machine:
            d["machine_id"] = self.machine["id"]
            d["machine_name"] = self.machine["name"]
            d["machine_type"] = self.machine.get("type", "")
        if self.candidates:
            d["candidates"] = [{"machine_id": c["id"], "name": c["name"]} for c in self.candidates]
        if self.question:
            d["question"] = self.question
        return d


def _aliases(machine: dict) -> list[str]:
    names = [machine["name"], machine["id"], *machine.get("aliases", [])]
    return [n for n in {normalize(n) for n in names} if n]


def resolve_machine(spoken: str, machines: list[dict]) -> Resolution:
    query = normalize(spoken)
    active = [m for m in machines if m.get("active", True)]
    if not query or not active:
        return Resolution("not_found")

    scored: list[tuple[float, dict]] = []
    for m in active:
        best = 0.0
        for alias in _aliases(m):
            if query == alias:
                best = 100.0
                break
            best = max(best, fuzz.WRatio(query, alias))
        scored.append((best, m))
    scored.sort(key=lambda p: p[0], reverse=True)

    top_score, top = scored[0]
    if top_score < MIN_SCORE:
        return Resolution("not_found")

    close = [m for s, m in scored if s >= MIN_SCORE and top_score - s <= AMBIGUITY_MARGIN]
    if top_score < 100.0 and len(close) > 1:
        names = [c["name"] for c in close[:2]]
        question = f"{names[0]} ah, {names[1]} ah?"
        return Resolution("ambiguous", candidates=close[:2], question=question)
    return Resolution("ok", machine=top)
