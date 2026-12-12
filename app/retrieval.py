"""Hybrid retrieval over tickets, manuals, chats, approved knowledge and uploads.

Two relevance signals, both with their own calibrated floor:
  * pure-Python TF-IDF over symptom words (always available, offline), and
  * Gemini embeddings for cross-language retrieval (used when configured).
A document must clear at least one floor before source/machine boosts are
applied, so a machine boost cannot turn an unrelated document into a fix.
Every returned match carries a source string so the answer can always cite it.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from .gemini import GeminiClient
from .gemini import gemini as default_gemini
from .intent import normalise_spoken
from .settings import settings

_TOKEN = re.compile(r"[a-z0-9]+")

# Machine names, fillers and generic fault words are removed before lexical
# scoring. Otherwise "CNC 3 cricket score" looks relevant to every CNC-3
# ticket, and the agent could invent a fix from an unrelated source.
_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "to", "of",
    "in", "on", "for", "and", "or", "with", "at", "by", "from", "enna",
    "la", "le", "ku", "ah", "um", "pannunga", "pannina", "panna", "aagudhu",
    "aagardhu", "aayiduchu", "varudhu", "irukku", "iruku", "illai", "illa",
    "machine", "problem", "fault", "issue", "please", "anna", "cnc", "pump",
    "loom", "one", "two", "three", "four", "five", "six", "seven", "eight",
    "nine", "ten", "onnu", "rendu", "moonu", "munu", "naalu", "nalu",
    "anju", "aaru", "yezhu", "ezhu", "ettu", "onbadhu", "pathu",
}
# Function words of the six supported languages (romanised). They carry no
# fault meaning and only dilute lexical relevance.
_STOPWORDS |= {
    # Hindi / Hinglish
    "hai", "ho", "raha", "rahi", "rahe", "mein", "me", "se", "ka", "ki", "ke", "ko", "aur",
    "kya", "nahi", "nahin", "bhaiya", "pe", "par", "hua", "gaya", "gayi",
    # Telugu
    "lo", "undi", "avuthundi", "ayindi", "nundi", "ga", "vasthundi", "ledu", "chala",
    # Kannada
    "alli", "ide", "aagthide", "aagide", "inda", "bartide", "hogide",
    # Malayalam
    "il", "undu", "aakunnu", "aayi", "ninnu", "poyi", "aanu",
}

# Offline cross-language expansion: a few high-value symptom words mapped to
# the English vocabulary of the manuals and tickets. Gemini embeddings cover
# the long tail when configured.
_EXPANSIONS: dict[str, tuple[str, ...]] = {
    "garam": ("hot", "overheating"), "soodu": ("hot", "overheating"),
    "choodu": ("hot", "overheating"), "bisi": ("hot", "overheating"),
    "awaaz": ("noise", "sound"), "aawaz": ("noise", "sound"), "shor": ("noise",),
    "sabdam": ("noise", "sound"), "shabda": ("noise", "sound"), "shabdam": ("noise", "sound"),
    "satham": ("noise", "sound"), "osai": ("noise", "sound"),
    "tapak": ("drip", "leak"), "risaav": ("leak",), "sorike": ("leak",),
    "ozhukunnu": ("leak",), "ozhukudhu": ("leak",),
    "adiyil": ("under",), "neeche": ("under",), "kelage": ("under",), "kizhe": ("under",),
    "atak": ("jam", "stuck"), "sikki": ("jam", "stuck"), "kudungi": ("jam", "stuck"),
    "toot": ("break",), "tootna": ("break",), "dhaaga": ("thread",), "daaram": ("thread",),
    "nool": ("thread",), "patta": ("belt",), "kampan": ("vibration",),
    "nadukkam": ("vibration",), "kam": ("low",), "kammi": ("low",), "takkuva": ("low",),
    "kinda": ("under",), "choodakunnu": ("hot", "overheating"), "mariyu": (), "mattu": (),
}
DEFAULT_MIN_SCORE = 0.20

# Additive rank boost by source kind. Tickets/knowledge give a concrete fix,
# part and manual page, so they are preferred over chat/manual free text.
_KIND_BOOST = {"ticket": 0.15, "knowledge": 0.15, "manual": 0.05, "chat": 0.0}


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            stem = word[:-len(suffix)]
            if (len(stem) > 2 and stem[-1] == stem[-2]
                    and stem[-1] in "bcdfgklmnprst"):
                stem = stem[:-1]
            return stem
    return word


def _tok(text: str) -> list[str]:
    out: list[str] = []
    for t in _TOKEN.findall(normalise_spoken(text)):
        if t in _STOPWORDS or t.isdigit():
            continue
        if t in _EXPANSIONS:
            out.extend(_stem(x) for x in _EXPANSIONS[t])
            continue
        out.append(_stem(t))
    return out


@dataclass
class Doc:
    kind: str          # ticket | manual | chat | knowledge
    source: str        # human-readable citation
    text: str
    machine_id: str | None
    machine_type: str | None
    fix: str
    part_sku: str
    manual_page: int | None
    technician: str | None


@dataclass
class Match:
    score: float
    doc: Doc
    lexical: float = 0.0
    semantic: float = 0.0


class RetrievalService:
    def __init__(self, conn: sqlite3.Connection,
                 gemini_client: GeminiClient | None = None):
        self.conn = conn
        self.docs: list[Doc] = []
        self._df: Counter = Counter()
        self._vecs: list[dict[str, float]] = []
        self.gemini = gemini_client or default_gemini
        self._embedder = self.gemini if self.gemini.available else None
        self._semantic_vecs: list[list[float]] | None = None
        self._semantic_runtime_failed = False
        self.last_status = "ok"
        self.last_best_score = 0.0
        self.last_backend = "tfidf"
        self.reindex()

    @property
    def min_score(self) -> float:
        try:
            return float(os.environ.get("RETRIEVAL_MIN_SCORE", settings.retrieval_min_score))
        except ValueError:
            return DEFAULT_MIN_SCORE

    @property
    def min_semantic(self) -> float:
        return settings.retrieval_min_semantic

    @property
    def semantic_available(self) -> bool:
        return bool(self._semantic_vecs) and not self._semantic_runtime_failed

    @property
    def backend_name(self) -> str:
        return self.gemini.name if self.semantic_available else "tfidf"

    # -- index build -------------------------------------------------------
    def reindex(self) -> None:
        self.docs = []
        for t in self.conn.execute("SELECT * FROM tickets ORDER BY date"):
            self.docs.append(Doc(
                kind="ticket",
                source=f"Past ticket {t['date']} ({t['machine_id']})",
                text=f"{t['machine_id']} {t['symptom']} {t['root_cause']} {t['fix']}",
                machine_id=t['machine_id'], machine_type=t['machine_type'],
                fix=t['fix'], part_sku=(t['parts_used'] or "").split(",")[0].strip(),
                manual_page=t['manual_page'], technician=t['technician'],
            ))
        for e in self.conn.execute("SELECT * FROM manual_excerpts"):
            self.docs.append(Doc(
                kind="manual",
                source=f"{e['doc']} page {e['page']}",
                text=e['text'], machine_id=None, machine_type=e['machine_type'],
                fix=e['text'], part_sku="", manual_page=e['page'], technician=None,
            ))
        for c in self.conn.execute("SELECT * FROM chats"):
            self.docs.append(Doc(
                kind="chat",
                source=f"Repair chat {c['date']} ({c['author']})",
                text=c['text'], machine_id=c['machine_id'], machine_type=c['machine_type'],
                fix=c['text'], part_sku="", manual_page=None, technician=c['author'],
            ))
        for k in self.conn.execute("SELECT * FROM knowledge WHERE approved=1"):
            self.docs.append(Doc(
                kind="knowledge",
                source=f"Approved knowledge {k['created_at'][:10]} ({k['author']})",
                text=f"{k['machine_id']} {k['symptom']} {k['what_worked']}",
                machine_id=k['machine_id'], machine_type=k['machine_type'],
                fix=k['what_worked'],
                part_sku=(k['parts_used'] or "").split(",")[0].strip(),
                manual_page=None, technician=k['author'],
            ))
        for c in self.conn.execute("SELECT * FROM ingested_chunks ORDER BY id"):
            self.docs.append(Doc(
                kind=c['kind'], source=c['source'], text=c['text'],
                machine_id=c['machine_id'], machine_type=c['machine_type'],
                fix=c['text'], part_sku="", manual_page=c['page'], technician=None,
            ))
        self._build_tfidf()
        self._build_embeddings()

    def _build_tfidf(self) -> None:
        self._df = Counter()
        tokenised = [_tok(d.text) for d in self.docs]
        for toks in tokenised:
            for term in set(toks):
                self._df[term] += 1
        n = max(len(self.docs), 1)
        self._vecs = []
        for toks in tokenised:
            tf = Counter(toks)
            vec = {}
            for term, count in tf.items():
                idf = math.log((1 + n) / (1 + self._df[term])) + 1
                vec[term] = count * idf
            self._vecs.append(_normalise(vec))

    def _build_embeddings(self) -> None:
        self._semantic_vecs = None
        if not self.gemini.available:
            return
        cache_keys = [_cache_key(self.gemini.embed_model, d.text) for d in self.docs]
        vectors: list[list[float] | None] = [None] * len(self.docs)
        missing_texts: list[str] = []
        missing_indexes: list[int] = []
        for i, key in enumerate(cache_keys):
            row = self.conn.execute(
                "SELECT vector_json FROM embeddings WHERE cache_key=?", (key,)
            ).fetchone()
            if row:
                try:
                    vectors[i] = json.loads(row["vector_json"])
                    continue
                except json.JSONDecodeError:
                    pass
            missing_texts.append(self.docs[i].text)
            missing_indexes.append(i)
        try:
            for start in range(0, len(missing_texts), 32):
                batch = missing_texts[start:start + 32]
                embedded = self.gemini.embed_documents(batch)
                for offset, vector in enumerate(embedded):
                    i = missing_indexes[start + offset]
                    vectors[i] = vector
                    self.conn.execute(
                        "INSERT OR REPLACE INTO embeddings (cache_key, plant_id, "
                        "model, text_hash, vector_json, created_at) "
                        "VALUES (?,?,?,?,?,?)",
                        (cache_keys[i], settings.plant_id, self.gemini.embed_model,
                         _text_hash(self.docs[i].text), json.dumps(vector),
                         datetime.now().isoformat(timespec="seconds")),
                    )
            self.conn.commit()
        except Exception:
            # Embedding failures must not prevent the offline index from serving.
            self._semantic_vecs = None
            return
        if vectors and all(isinstance(v, list) and v for v in vectors):
            self._semantic_vecs = vectors  # type: ignore[assignment]

    # -- query -------------------------------------------------------------
    def search(self, query: str, machine_type: str | None = None,
               machine_id: str | None = None, top_k: int = 3) -> list[Match]:
        if not self.docs:
            return []
        qtf = Counter(_tok(query))
        n = max(len(self.docs), 1)
        qvec = {}
        for term, count in qtf.items():
            idf = math.log((1 + n) / (1 + self._df.get(term, 0))) + 1
            qvec[term] = count * idf
        qvec = _normalise(qvec)

        semantic_q: list[float] | None = None
        if self.semantic_available:
            search_text = query
            if settings.retrieval_query_rewrite:
                try:
                    search_text = self.gemini.rewrite_query(query) or query
                except Exception:
                    # Rewrite is optional; embed the original transcript.
                    search_text = query
            try:
                semantic_q = self.gemini.embed_query(search_text)
                self.last_backend = "gemini"
            except Exception:
                semantic_q = None
                self.last_backend = "tfidf"

        scored: list[Match] = []
        best_relevance = 0.0
        manual_requested = re.search(
            r"\b(manual|procedure|page|steps?)\b", query, re.IGNORECASE)
        for i, (doc, dvec) in enumerate(zip(self.docs, self._vecs, strict=False)):
            # A fix for another machine family (a CNC ticket for a pump) is not a
            # verified fix for this machine, however similar the words are.
            if machine_type and doc.machine_type not in (None, "", "ANY", machine_type):
                continue
            lexical = _dot(qvec, dvec)
            semantic = 0.0
            if semantic_q is not None and self._semantic_vecs:
                semantic = _cosine(semantic_q, self._semantic_vecs[i])
            best_relevance = max(best_relevance, lexical, semantic)
            # Each signal has its own floor. Machine/source boosts only rank
            # documents that are already relevant on their own.
            if lexical < self.min_score and semantic < self.min_semantic:
                continue
            if semantic >= self.min_semantic:
                score = 0.6 * semantic + 0.4 * lexical
            else:
                score = lexical
            if manual_requested and doc.kind == "manual":
                score += 0.35
            score += _KIND_BOOST.get(doc.kind, 0.0)
            if machine_id and doc.machine_id == machine_id:
                score += 0.25
            if machine_type and doc.machine_type in (machine_type, "ANY"):
                score += 0.10
            scored.append(Match(score=score, doc=doc, lexical=lexical,
                                semantic=semantic))

        self.last_best_score = best_relevance
        self.last_status = "ok" if scored else "no_verified_fix"
        if semantic_q is None:
            self.last_backend = "tfidf"
        scored.sort(key=lambda m: m.score, reverse=True)
        return scored[:top_k]


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _cache_key(model: str, text: str) -> str:
    return hashlib.sha256(f"{model}|{settings.gemini_embed_dim}|{text}".encode()).hexdigest()


def _normalise(vec: dict[str, float]) -> dict[str, float]:
    norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
    return {k: v / norm for k, v in vec.items()}


def _dot(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0.0) for k, v in a.items())


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)
