from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from app.config import Settings
from app.domain.store import MemoryStore
from app.ingest.pipeline import ingest_directory
from app.retrieval.models import HashEmbedder
from app.retrieval.service import RetrievalService
from app.seed import seed_all

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 3)


def make_settings(**kw) -> Settings:
    kw.setdefault("app_env", "test")
    kw.setdefault("store_backend", "memory")
    kw.setdefault("open_console", False)  # tests exercise the locked console unless they opt in
    return Settings(_env_file=None, **kw)


@pytest.fixture(scope="session")
def indexed_store():
    """A store seeded and fully indexed from the synthetic corpus (built once per run)."""
    store = MemoryStore()
    seed_all(store)
    ingest_directory(store, HashEmbedder(), ROOT / "data" / "corpus")
    return store


@pytest.fixture
def retrieval(indexed_store):
    return RetrievalService(indexed_store, HashEmbedder(), None, make_settings())
