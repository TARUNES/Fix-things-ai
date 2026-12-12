"""Small Gemini REST client with deterministic fallbacks.

Three jobs only:
  1. understand a short push-to-talk audio clip (transcript + structured hints),
  2. embed documents/queries for cross-language retrieval,
  3. write a Tanglish reply from retrieved evidence.

The model never decides whether a write is allowed.  Callers must validate its
output, and the read-back gate remains the only path to a write.
"""
from __future__ import annotations

import base64
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from .settings import settings

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


@dataclass
class Usage:
    tokens_in: int = 0
    tokens_out: int = 0

    def add(self, other: Usage) -> None:
        self.tokens_in += other.tokens_in
        self.tokens_out += other.tokens_out


@dataclass
class Understanding:
    transcript: str = ""
    machine_id: str | None = None
    symptoms: list[str] = field(default_factory=list)
    danger: list[str] = field(default_factory=list)
    priority: str | None = None
    confidence: float = 0.0
    usage: Usage = field(default_factory=Usage)


class GeminiError(RuntimeError):
    pass


class GeminiClient:
    def __init__(self, api_key: str | None = None, model: str | None = None,
                 embed_model: str | None = None, timeout_s: float | None = None) -> None:
        self.api_key = api_key if api_key is not None else settings.gemini_api_key
        self.model = model or settings.gemini_model
        self.embed_model = embed_model or settings.gemini_embed_model
        self.timeout_s = timeout_s or settings.gemini_timeout_s
        self.usage = Usage()
        self._failed = False

    @property
    def available(self) -> bool:
        return bool(self.api_key) and not self._failed

    @property
    def name(self) -> str:
        return f"gemini:{self.model}" if self.available else "offline"

    # -- transport ---------------------------------------------------------
    def _post(self, model: str, action: str, payload: dict) -> dict:
        if not self.api_key:
            raise GeminiError("GEMINI_API_KEY is not configured")
        url = f"{BASE_URL}/models/{model}:{action}"
        last: Exception | None = None
        transient_statuses = (429, 500, 502, 503, 504)
        for attempt in range(settings.gemini_max_retries + 1):
            try:
                response = httpx.post(
                    url, headers={"x-goog-api-key": self.api_key},
                    json=payload, timeout=self.timeout_s,
                )
                if response.status_code in (401, 403):
                    # Bad/expired credentials will not recover by retrying.
                    self._failed = True
                    raise GeminiError(f"Gemini authentication HTTP {response.status_code}")
                if response.status_code in transient_statuses:
                    raise GeminiError(f"Gemini transient HTTP {response.status_code}")
                if response.status_code >= 400:
                    # Bad request/model name: fail this call, but do not poison
                    # the whole session. A corrected setting can work next call.
                    raise GeminiError(f"Gemini HTTP {response.status_code}")
                return response.json()
            except Exception as exc:  # noqa: BLE001 - network boundary
                last = exc
                transient = "transient" in str(exc)
                if self._failed or not transient or attempt >= settings.gemini_max_retries:
                    break
                time.sleep(min(4.0, 0.5 * 2 ** attempt))
        raise GeminiError(str(last))

    @staticmethod
    def _usage(data: dict) -> Usage:
        meta = data.get("usageMetadata") or {}
        return Usage(int(meta.get("promptTokenCount", 0) or 0),
                     int(meta.get("candidatesTokenCount", 0) or 0))

    def _generate_json(self, prompt: str, schema: dict, *, audio: bytes | None = None,
                       mime_type: str = "audio/webm") -> tuple[dict, Usage]:
        parts: list[dict[str, Any]] = [{"text": prompt}]
        if audio:
            parts.append({"inline_data": {
                "mime_type": mime_type,
                "data": base64.b64encode(audio).decode("ascii"),
            }})
        payload = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": 0.0,
                "response_mime_type": "application/json",
                "response_schema": schema,
            },
        }
        data = self._post(self.model, "generateContent", payload)
        usage = self._usage(data)
        self.usage.add(usage)
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text), usage
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise GeminiError(f"could not parse Gemini JSON: {data}") from exc

    # -- audio understanding ----------------------------------------------
    def understand_audio(self, audio: bytes, mime_type: str,
                         machine_ids: list[str]) -> Understanding:
        schema = {
            "type": "OBJECT",
            "properties": {
                "transcript": {"type": "STRING"},
                "machine_id": {"type": "STRING", "nullable": True},
                "symptoms": {"type": "ARRAY", "items": {"type": "STRING"}},
                "danger": {"type": "ARRAY", "items": {"type": "STRING"}},
                "priority": {"type": "STRING", "nullable": True},
                "confidence": {"type": "NUMBER"},
            },
            "required": ["transcript", "symptoms", "danger", "confidence"],
        }
        prompt = (
            "You are a factory-floor transcriber. Transcribe the operator's "
            "Tanglish (Tamil + English) audio accurately in Roman script. "
            "Extract machine_id only when it is explicitly spoken; choose only "
            f"from this list: {machine_ids}. If it is unclear, return null. "
            "Extract symptom words, hazard words (smoke, sparks, fire, shock, "
            "hot oil), and priority (high/medium/low) only when stated. "
            "Never infer a machine or a hazard that was not spoken. "
            "confidence is 0..1 for the machine/transcript, lower in noise."
        )
        data, usage = self._generate_json(prompt, schema, audio=audio,
                                          mime_type=mime_type)
        return Understanding(
            transcript=str(data.get("transcript", "")),
            machine_id=data.get("machine_id") or None,
            symptoms=[str(s) for s in data.get("symptoms", [])],
            danger=[str(s) for s in data.get("danger", [])],
            priority=data.get("priority") or None,
            confidence=max(0.0, min(1.0, float(data.get("confidence", 0.0) or 0.0))),
            usage=usage,
        )

    # -- embeddings --------------------------------------------------------
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        requests = [{
            "model": f"models/{self.embed_model}",
            "content": {"parts": [{"text": t[:8000]}]},
            "taskType": "RETRIEVAL_DOCUMENT",
            "outputDimensionality": settings.gemini_embed_dim,
        } for t in texts]
        data = self._post(self.embed_model, "batchEmbedContents",
                          {"requests": requests})
        vectors = [e.get("values", []) for e in data.get("embeddings", [])]
        if len(vectors) != len(texts):
            raise GeminiError("embedding count mismatch")
        return vectors

    def embed_query(self, text: str) -> list[float]:
        data = self._post(self.embed_model, "embedContent", {
            "model": f"models/{self.embed_model}",
            "content": {"parts": [{"text": text[:4000]}]},
            "taskType": "RETRIEVAL_QUERY",
            "outputDimensionality": settings.gemini_embed_dim,
        })
        vector = (data.get("embedding") or {}).get("values")
        if not vector:
            raise GeminiError("empty query embedding")
        return vector

    def rewrite_query(self, text: str) -> str:
        schema = {"type": "OBJECT", "properties": {"query": {"type": "STRING"}},
                  "required": ["query"]}
        data, _ = self._generate_json(
            "Rewrite this Tanglish machine fault as a short English search query "
            "using maintenance vocabulary. Keep it under 16 words. Do not answer "
            f"the fault.\nFault: {text}", schema)
        return str(data.get("query", "")).strip()

    # -- grounded answer ---------------------------------------------------
    def grounded_answer(self, question: str, sources: list[dict]) -> tuple[str, list[int]] | None:
        """Return (answer, cited source indexes), or None if the model invents
        a citation. The caller must then use the deterministic template."""
        if not sources:
            return None
        context = [{"id": i, **s} for i, s in enumerate(sources)]
        schema = {
            "type": "OBJECT",
            "properties": {
                "answer": {"type": "STRING"},
                "source_ids": {"type": "ARRAY", "items": {"type": "INTEGER"}},
            },
            "required": ["answer", "source_ids"],
        }
        prompt = (
            "Answer the operator in short, natural Tanglish using ONLY the "
            "context below. Do not add a repair step that is not in the context. "
            "Return the ids of the sources you used. Never invent an id.\n"
            f"Question: {question}\nContext: {json.dumps(context, ensure_ascii=False)}"
        )
        data, _ = self._generate_json(prompt, schema)
        answer = str(data.get("answer", "")).strip()
        ids = data.get("source_ids")
        if not answer or not isinstance(ids, list) or not ids:
            return None
        clean_ids: list[int] = []
        for value in ids:
            if not isinstance(value, int) or value < 0 or value >= len(sources):
                return None
            if value not in clean_ids:
                clean_ids.append(value)
        # Page numbers in the prose must also be present in the evidence.
        allowed_pages = {str(s.get("manual_page")) for s in sources if s.get("manual_page")}
        for page in re.findall(r"page\s+(\d+)", answer, flags=re.IGNORECASE):
            if page not in allowed_pages:
                return None
        return answer, clean_ids


def validate_grounded_answer(data: dict, source_count: int) -> list[int] | None:
    """Standalone validator used by tests and callers with pre-built output."""
    ids = data.get("source_ids")
    if not isinstance(ids, list) or not ids:
        return None
    if any(not isinstance(i, int) or i < 0 or i >= source_count for i in ids):
        return None
    return ids


gemini = GeminiClient()
