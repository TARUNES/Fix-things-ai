"""retrieve_knowledge: query rewrite -> embed -> filtered vector search -> threshold."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from app.config import Settings
from app.domain.store import Store
from app.retrieval.models import Embedder, TextModel

# Offline fallback for Tanglish -> English when no text model is configured.
GLOSSARY = {
    "aagudhu": "", "aguthu": "", "irukku": "", "varudhu": "", "varuthu": "", "la": "", "ku": "",
    "romba": "very", "konjam": "slightly", "sathham": "noise", "satham": "noise",
    "soodu": "hot", "soodaagudhu": "overheating", "soodaaguthu": "overheating",
    "kasiyudhu": "leaking", "kasivu": "leak", "ozhugudhu": "leaking", "ootradhu": "leaking",
    "nikkudhu": "stops", "nikkala": "stops", "start": "start", "aagala": "not starting",
    "kammi": "low", "athigam": "high", "adikkudhu": "hitting", "adikuthu": "hitting",
    "aduthu": "", "vibrate": "vibration", "alluthu": "vibration", "nadungudhu": "vibration",
    "vaasanai": "smell", "pugai": "smoke", "theepori": "spark", "thee": "fire",
    "ennai": "oil", "yennai": "oil", "thanni": "water", "kaatru": "air",
    "belt": "belt", "bearing": "bearing", "seal": "seal", "pump": "pump", "motor": "motor",
    "pressure": "pressure", "coolant": "coolant", "spindle": "spindle", "tool": "tool",
    "ah": "", "oda": "", "illa": "not", "ille": "not", "mari": "like", "pola": "like",
    "problem": "fault", "prechana": "fault", "sari": "", "pannunga": "", "pannanum": "",
}


def rewrite_offline(text: str) -> str:
    out = []
    for tok in re.findall(r"[A-Za-z0-9]+", text):
        mapped = GLOSSARY.get(tok.lower(), tok)
        if mapped:
            out.append(mapped)
    return " ".join(out)


_REWRITE_PROMPT = (
    "You help a factory maintenance search engine. The operator described a machine fault in "
    "Tamil, English or mixed Tanglish. Rewrite it as one short English search query that "
    "contains the machine part, the symptom and any fluid or sound mentioned. Do not add facts. "
    "Output only the query.\n\nOperator said: {text}"
)

PART_RE = re.compile(r"\b[A-Z]{2,5}-[A-Z0-9]{2,6}\b")

_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"]


def format_citation(source_type: str, source_ref: str, iso_date: str, page: int | None,
                    title: str = "", today: date | None = None) -> str:
    """Spoken citation: '12 March ticket', 'CNC manual page 41'."""
    today = today or date.today()
    when = ""
    if iso_date:
        try:
            d = date.fromisoformat(iso_date[:10])
            when = f"{d.day} {_MONTHS[d.month - 1]}"
            if d.year != today.year:
                when += f" {d.year}"
        except ValueError:
            when = iso_date
    if source_type == "manual":
        name = title.replace(" manual", "").replace(" Manual", "").strip()
        return f"{name + ' ' if name else ''}manual page {page}" if page else f"{title} manual"
    if source_type == "ticket":
        return f"{when} ticket" if when else f"ticket {source_ref}"
    if source_type == "chat":
        return f"repair chat of {when}" if when else "repair chat"
    if source_type == "note":
        return f"approved supervisor note of {when}" if when else "approved supervisor note"
    return source_ref


@dataclass
class Hit:
    source_type: str
    source_ref: str
    date: str
    page: int | None
    snippet: str
    score: float
    citation: str
    machine_id: str = ""
    parts: list[str] = field(default_factory=list)  # spare part ids mentioned in the source

    def to_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class RetrievalResult:
    status: str  # "ok" | "no_verified_fix"
    query_en: str
    hits: list[Hit] = field(default_factory=list)
    best_score: float = 0.0

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "query_en": self.query_en,
            "results": [h.to_dict() for h in self.hits],
            "best_score": round(self.best_score, 3),
        }


DEFAULT_MIN_SCORE = {"hash": 0.22, "genai": 0.55}


class RetrievalService:
    def __init__(self, store: Store, embedder: Embedder, text_model: TextModel | None,
                 settings: Settings) -> None:
        self._store = store
        self._embedder = embedder
        self._text = text_model
        self._s = settings

    min_score_override: float | None = None  # set from admin settings at runtime

    @property
    def min_score(self) -> float:
        if self.min_score_override is not None:
            return self.min_score_override
        if self._s.retrieval_min_score is not None:
            return self._s.retrieval_min_score
        return DEFAULT_MIN_SCORE.get(self._embedder.name, 0.5)

    def rewrite(self, symptom_text: str, machine_name: str = "") -> str:
        if self._text:
            try:
                q = self._text.generate(_REWRITE_PROMPT.format(text=symptom_text)).strip()
                if q:
                    return f"{machine_name} {q}".strip()
            except Exception:  # model outage must not break retrieval
                pass
        return f"{machine_name} {rewrite_offline(symptom_text)}".strip()

    def retrieve(self, symptom_text: str, machine_id: str = "", top_k: int | None = None,
                 today: date | None = None) -> RetrievalResult:
        top_k = top_k or self._s.retrieval_top_k
        machine = self._store.get("machines", machine_id) if machine_id else None
        machine_type = (machine or {}).get("type", "")
        # The machine scope is applied as a filter; repeating its name in the query text would
        # only add lexical noise that matches every document of that machine family.
        query_en = self.rewrite(symptom_text)
        vector = self._embedder.embed_query(query_en)

        where = [("machine_scope", "array_contains", machine_type or machine_id)] if (
            machine_type or machine_id) else None
        raw = self._store.find_nearest("knowledge_chunks", vector, top_k * 3, where)

        hits: list[Hit] = []
        for doc, score in raw:
            if machine_id and doc.get("machine_id") == machine_id:
                score += self._s.same_machine_boost
            hits.append(Hit(
                source_type=doc["source_type"], source_ref=doc["source_ref"],
                date=doc.get("date", ""), page=doc.get("page"),
                snippet=doc["text"][:320].strip(), score=round(score, 4),
                citation=format_citation(doc["source_type"], doc["source_ref"],
                                         doc.get("date", ""), doc.get("page"),
                                         doc.get("title", ""), today),
                machine_id=doc.get("machine_id", ""),
                parts=sorted(set(PART_RE.findall(doc["text"]))),
            ))
        hits.sort(key=lambda h: h.score, reverse=True)
        best = hits[0].score if hits else 0.0
        if best < self.min_score:
            return RetrievalResult("no_verified_fix", query_en, [], best)
        kept = [h for h in hits if h.score >= self.min_score][:top_k]
        return RetrievalResult("ok", query_en, kept, best)
