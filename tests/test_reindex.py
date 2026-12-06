"""Changing the embedding model re-embeds the knowledge base automatically at startup."""

from app.container import build_container
from app.domain.store import MemoryStore
from app.ingest.pipeline import index_is_current, ingest_directory
from app.main import prepare_knowledge
from app.retrieval.models import HashEmbedder
from app.seed import seed_all
from tests.conftest import ROOT, make_settings


def test_model_change_triggers_reembed():
    store = MemoryStore()
    seed_all(store)
    ingest_directory(store, HashEmbedder(512), ROOT / "data/corpus/tickets/..")
    old = HashEmbedder(512)
    assert index_is_current(store, old)

    new = HashEmbedder(256)  # stands in for switching to a different embedding model
    c = build_container(make_settings(), store=store, embedder=new)
    prepare_knowledge(c)
    chunks = store.list("knowledge_chunks")
    assert chunks and all(len(ch["embedding"]) == 256 for ch in chunks)
    assert index_is_current(store, new)
    assert c.retrieval.retrieve("nozzle clog under extrusion", "printer-a1").status == "ok"


def test_empty_store_with_demo_flag_is_seeded_and_indexed():
    store = MemoryStore()
    c = build_container(make_settings(auto_seed_demo=True), store=store, embedder=HashEmbedder())
    prepare_knowledge(c)
    assert store.list("machines") and store.list("knowledge_chunks")
    assert index_is_current(store, c.embedder)
