"""Embedding and text-generation backends.

`hash` embeddings are an offline fallback (lexical overlap only). They keep the whole system
runnable without credentials but do NOT match Tanglish to English semantically; use the
`genai` backend for real cross-language retrieval.
"""

from __future__ import annotations

import hashlib
import math
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

from app.config import Settings

_STOP = {
    "the", "a", "an", "is", "are", "was", "were", "of", "to", "in", "on", "and", "or", "for",
    "with", "at", "by", "it", "this", "that", "be", "as", "from", "has", "have", "had", "if",
    "then", "than", "not", "no", "so", "do", "did", "does", "we", "our", "you", "your",
}


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    out = []
    for w in words:
        if w in _STOP or len(w) < 2:
            continue
        for suffix in ("ing", "ed", "es", "s"):  # crude stemming
            if len(w) > len(suffix) + 3 and w.endswith(suffix):
                w = w[: -len(suffix)]
                break
        out.append(w)
    return out


class Embedder(Protocol):
    dim: int
    name: str

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class HashEmbedder:
    name = "hash"

    def __init__(self, dim: int = 512) -> None:
        self.dim = dim

    def _vec(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        toks = tokenize(text)
        grams = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False)]
        for g in grams:
            h = int.from_bytes(hashlib.blake2b(g.encode(), digest_size=8).digest(), "big")
            vec[h % self.dim] += 1.0 if "_" not in g else 0.5
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


def _genai_client(settings: Settings):
    from google import genai

    return genai.Client(
        vertexai=True, project=settings.google_cloud_project,
        location=settings.google_cloud_location,
    )


class GenAIEmbedder:
    name = "genai"

    def __init__(self, settings: Settings) -> None:
        self._s = settings
        self.dim = settings.embed_dim
        self._client = _genai_client(settings)

    def _embed(self, texts: list[str], task: str) -> list[list[float]]:
        from google.genai import types

        cfg = types.EmbedContentConfig(task_type=task, output_dimensionality=self.dim)

        def one_batch(batch: list[str]) -> list[list[float]]:
            resp = self._client.models.embed_content(
                model=self._s.embed_model, contents=batch, config=cfg
            )
            return [_normalize(e.values) for e in resp.embeddings]

        size = max(1, self._s.embed_batch_size)
        batches = [texts[i : i + size] for i in range(0, len(texts), size)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            return [v for part in pool.map(one_batch, batches) for v in part]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts, "RETRIEVAL_DOCUMENT")

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text], "RETRIEVAL_QUERY")[0]


def _normalize(values) -> list[float]:
    vals = list(values)
    norm = math.sqrt(sum(v * v for v in vals)) or 1.0
    return [v / norm for v in vals]


class TextModel(Protocol):
    def generate(self, prompt: str) -> str: ...


class GenAIText:
    def __init__(self, settings: Settings) -> None:
        self._s = settings
        self._client = _genai_client(settings)

    def generate(self, prompt: str) -> str:
        resp = self._client.models.generate_content(model=self._s.text_model, contents=prompt)
        return (resp.text or "").strip()


def build_embedder(settings: Settings) -> Embedder:
    return GenAIEmbedder(settings) if settings.embed_backend == "genai" else HashEmbedder()


def build_text_model(settings: Settings) -> TextModel | None:
    return GenAIText(settings) if settings.text_backend == "genai" else None
