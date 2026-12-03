"""Original uploaded documents: local folder for dev, Cloud Storage in production."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from app.config import Settings


class BlobStore(Protocol):
    def save(self, name: str, data: bytes) -> str: ...
    def load(self, ref: str) -> bytes: ...
    def delete(self, ref: str) -> None: ...


class LocalBlobStore:
    def __init__(self, root: str) -> None:
        self._root = Path(root)
        self._root.mkdir(parents=True, exist_ok=True)

    def _safe(self, name: str) -> Path:
        path = (self._root / Path(name).name).resolve()  # strip any directory parts
        if self._root.resolve() not in path.parents:
            raise ValueError("invalid blob name")
        return path

    def save(self, name: str, data: bytes) -> str:
        self._safe(name).write_bytes(data)
        return Path(name).name

    def load(self, ref: str) -> bytes:
        return self._safe(ref).read_bytes()

    def delete(self, ref: str) -> None:
        self._safe(ref).unlink(missing_ok=True)


class GCSBlobStore:
    def __init__(self, bucket: str, project: str) -> None:
        from google.cloud import storage

        self._bucket = storage.Client(project=project).bucket(bucket)

    def save(self, name: str, data: bytes) -> str:
        ref = f"uploads/{Path(name).name}"
        self._bucket.blob(ref).upload_from_string(data)
        return ref

    def load(self, ref: str) -> bytes:
        return self._bucket.blob(ref).download_as_bytes()

    def delete(self, ref: str) -> None:
        self._bucket.blob(ref).delete()


def build_blob_store(settings: Settings) -> BlobStore:
    if settings.blob_backend == "gcs":
        return GCSBlobStore(settings.gcs_bucket, settings.google_cloud_project)
    return LocalBlobStore(settings.blob_path)
