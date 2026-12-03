"""Document store abstraction. Memory/file for local use, Firestore for production.

All values are plain dicts so domain models stay independent of the backend.
"""

from __future__ import annotations

import copy
import json
import math
import os
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any, Protocol

# A filter is (field, op, value); op is "==" or "array_contains".
Filter = tuple[str, str, Any]


class Store(Protocol):
    def get(self, coll: str, doc_id: str) -> dict | None: ...
    def put(self, coll: str, doc_id: str, data: dict) -> None: ...
    def create(self, coll: str, doc_id: str, data: dict) -> bool: ...
    def update(self, coll: str, doc_id: str, fn: Callable[[dict], dict | None]) -> dict | None: ...
    def delete(self, coll: str, doc_id: str) -> None: ...
    def list(
        self,
        coll: str,
        where: list[Filter] | None = None,
        order_by: str | None = None,
        descending: bool = False,
        limit: int | None = None,
    ) -> list[dict]: ...
    def find_nearest(
        self, coll: str, vector: list[float], k: int, where: list[Filter] | None = None
    ) -> list[tuple[dict, float]]: ...


def _matches(doc: dict, where: list[Filter] | None) -> bool:
    for field, op, value in where or []:
        actual = doc.get(field)
        if op == "==":
            if actual != value:
                return False
        elif op == "array_contains":
            if not isinstance(actual, list) or value not in actual:
                return False
        else:
            raise ValueError(f"unsupported filter op {op}")
    return True


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


class MemoryStore:
    """Thread-safe in-memory store. Pass `path` to persist snapshots to a JSON file."""

    def __init__(self, path: str | None = None) -> None:
        self._data: dict[str, dict[str, dict]] = {}
        self._lock = threading.RLock()
        self._batch_depth = 0
        self._dirty = False
        self._path = Path(path) if path else None
        if self._path and self._path.exists():
            try:
                self._data = json.loads(self._path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                self._data = {}

    def _flush(self) -> None:
        if not self._path or self._batch_depth:
            self._dirty = bool(self._path)
            return
        self._write()

    def _write(self) -> None:
        self._dirty = False
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, ensure_ascii=False), encoding="utf-8")
        # Windows can briefly lock the target (antivirus, indexer); retry before giving up.
        for attempt in range(6):
            try:
                os.replace(tmp, self._path)
                return
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.05 * (attempt + 1))

    @contextmanager
    def batch(self):
        """Defer file writes until the block ends (bulk ingestion)."""
        with self._lock:
            self._batch_depth += 1
        try:
            yield self
        finally:
            with self._lock:
                self._batch_depth -= 1
                if self._batch_depth == 0 and self._dirty and self._path:
                    self._write()

    def get(self, coll: str, doc_id: str) -> dict | None:
        with self._lock:
            doc = self._data.get(coll, {}).get(doc_id)
            return copy.deepcopy(doc) if doc is not None else None

    def put(self, coll: str, doc_id: str, data: dict) -> None:
        with self._lock:
            self._data.setdefault(coll, {})[doc_id] = copy.deepcopy(data)
            self._flush()

    def create(self, coll: str, doc_id: str, data: dict) -> bool:
        with self._lock:
            bucket = self._data.setdefault(coll, {})
            if doc_id in bucket:
                return False
            bucket[doc_id] = copy.deepcopy(data)
            self._flush()
            return True

    def update(self, coll: str, doc_id: str, fn: Callable[[dict], dict | None]) -> dict | None:
        """Atomic read-modify-write. `fn` returns the new doc, or None to leave it unchanged."""
        with self._lock:
            current = self._data.get(coll, {}).get(doc_id)
            if current is None:
                return None
            result = fn(copy.deepcopy(current))
            if result is None:
                return copy.deepcopy(current)
            self._data[coll][doc_id] = copy.deepcopy(result)
            self._flush()
            return copy.deepcopy(result)

    def delete(self, coll: str, doc_id: str) -> None:
        with self._lock:
            self._data.get(coll, {}).pop(doc_id, None)
            self._flush()

    def list(
        self,
        coll: str,
        where: list[Filter] | None = None,
        order_by: str | None = None,
        descending: bool = False,
        limit: int | None = None,
    ) -> list[dict]:
        with self._lock:
            docs = [copy.deepcopy(d) for d in self._data.get(coll, {}).values() if _matches(d, where)]
        if order_by:
            docs.sort(key=lambda d: (d.get(order_by) is None, d.get(order_by)), reverse=descending)
        return docs[:limit] if limit else docs

    def find_nearest(
        self, coll: str, vector: list[float], k: int, where: list[Filter] | None = None
    ) -> list[tuple[dict, float]]:
        with self._lock:
            docs = [d for d in self._data.get(coll, {}).values() if _matches(d, where)]
            scored = [
                (copy.deepcopy(d), cosine(vector, d["embedding"]))
                for d in docs
                if d.get("embedding")
            ]
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:k]


class FirestoreStore:
    """Firestore-backed store. Vector search needs a vector index (see infra/)."""

    def __init__(self, project: str, database: str = "(default)") -> None:
        from google.cloud import firestore

        self._fs = firestore
        self._client = firestore.Client(project=project, database=database)

    # embeddings are stored as Firestore Vector values
    def _encode(self, data: dict) -> dict:
        out = dict(data)
        if isinstance(out.get("embedding"), list):
            from google.cloud.firestore_v1.vector import Vector

            out["embedding"] = Vector(out["embedding"])
        return out

    @staticmethod
    def _decode(data: dict | None) -> dict | None:
        if data is None:
            return None
        out = dict(data)
        if out.get("embedding") is not None and not isinstance(out["embedding"], list):
            out["embedding"] = list(out["embedding"])
        return out

    def get(self, coll: str, doc_id: str) -> dict | None:
        snap = self._client.collection(coll).document(doc_id).get()
        return self._decode(snap.to_dict()) if snap.exists else None

    def put(self, coll: str, doc_id: str, data: dict) -> None:
        self._client.collection(coll).document(doc_id).set(self._encode(data))

    def create(self, coll: str, doc_id: str, data: dict) -> bool:
        from google.api_core.exceptions import AlreadyExists

        try:
            self._client.collection(coll).document(doc_id).create(self._encode(data))
            return True
        except AlreadyExists:
            return False

    def update(self, coll: str, doc_id: str, fn: Callable[[dict], dict | None]) -> dict | None:
        ref = self._client.collection(coll).document(doc_id)
        fs = self._fs

        @fs.transactional
        def _run(txn):
            snap = ref.get(transaction=txn)
            if not snap.exists:
                return None
            current = self._decode(snap.to_dict())
            result = fn(dict(current))
            if result is None:
                return current
            txn.set(ref, self._encode(result))
            return result

        return _run(self._client.transaction())

    def delete(self, coll: str, doc_id: str) -> None:
        self._client.collection(coll).document(doc_id).delete()

    def _query(self, coll: str, where: list[Filter] | None):
        from google.cloud.firestore_v1.base_query import FieldFilter

        q = self._client.collection(coll)
        for field, op, value in where or []:
            q = q.where(filter=FieldFilter(field, op, value))
        return q

    def list(
        self,
        coll: str,
        where: list[Filter] | None = None,
        order_by: str | None = None,
        descending: bool = False,
        limit: int | None = None,
    ) -> list[dict]:
        q = self._query(coll, where)
        if order_by:
            direction = self._fs.Query.DESCENDING if descending else self._fs.Query.ASCENDING
            q = q.order_by(order_by, direction=direction)
        if limit:
            q = q.limit(limit)
        return [self._decode(s.to_dict()) for s in q.stream()]

    def find_nearest(
        self, coll: str, vector: list[float], k: int, where: list[Filter] | None = None
    ) -> list[tuple[dict, float]]:
        from google.cloud.firestore_v1.base_vector_query import DistanceMeasure
        from google.cloud.firestore_v1.vector import Vector

        q = self._query(coll, where).find_nearest(
            vector_field="embedding",
            query_vector=Vector(vector),
            distance_measure=DistanceMeasure.COSINE,
            limit=k,
            distance_result_field="_distance",
        )
        out = []
        for snap in q.stream():
            doc = self._decode(snap.to_dict())
            distance = doc.pop("_distance", 1.0)
            out.append((doc, 1.0 - float(distance)))  # cosine similarity
        return out


def batched(store: Store):
    """Context manager that defers persistence for stores that support it."""
    return store.batch() if hasattr(store, "batch") else nullcontext()


def build_store(settings) -> Store:
    if settings.store_backend == "firestore":
        return FirestoreStore(settings.google_cloud_project)
    if settings.store_backend == "file":
        return MemoryStore(settings.store_path)
    return MemoryStore()
