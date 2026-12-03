"""Wires settings, store, retrieval, messaging and the live backend into one object."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from app.adapters.blobs import BlobStore, build_blob_store
from app.adapters.messaging import Messenger, build_messenger
from app.config import Settings
from app.domain.store import Store, build_store
from app.events import EventBus
from app.retrieval.models import Embedder, TextModel, build_embedder, build_text_model
from app.retrieval.service import RetrievalService
from app.voice.live import LiveBackend


@dataclass
class CallSlot:
    """A call that may outlive its WebSocket for a short grace period (reconnect/resume)."""

    state: object
    controller: object | None = None
    detached_at: float | None = None


@dataclass
class Container:
    settings: Settings
    store: Store
    embedder: Embedder
    text_model: TextModel | None
    retrieval: RetrievalService
    messenger: Messenger
    blobs: BlobStore
    bus: EventBus
    live: LiveBackend
    calls: dict[str, CallSlot] = field(default_factory=dict)
    started_at: float = field(default_factory=time.time)

    def runtime(self) -> dict:
        """Admin-editable thresholds stored in Firestore, falling back to environment values."""
        s = self.settings
        stored = self.store.get("settings", "runtime") or {}
        return {
            "downtime_escalation_minutes": stored.get(
                "downtime_escalation_minutes", s.downtime_escalation_minutes),
            "retrieval_min_score": stored.get("retrieval_min_score", self.retrieval.min_score),
            "supervisor_contact": stored.get("supervisor_contact", s.supervisor_contact),
            "plant_name": stored.get("plant_name", s.plant_name),
            "max_session_seconds": stored.get("max_session_seconds", s.max_session_seconds),
            "unintelligible_limit": stored.get("unintelligible_limit", s.unintelligible_limit),
        }


def build_live_backend(settings: Settings) -> LiveBackend:
    if settings.live_backend == "genai":
        from app.voice.genai_live import GenAILiveBackend

        return GenAILiveBackend(settings)
    from app.voice.fake_live import FakeLiveBackend

    return FakeLiveBackend()


def build_container(settings: Settings, **overrides) -> Container:
    store = overrides.pop("store", None) or build_store(settings)
    embedder = overrides.pop("embedder", None) or build_embedder(settings)
    text_model = overrides.pop("text_model", None) or build_text_model(settings)
    retrieval = RetrievalService(store, embedder, text_model, settings)
    container = Container(
        settings=settings, store=store, embedder=embedder, text_model=text_model,
        retrieval=retrieval,
        messenger=overrides.pop("messenger", None) or build_messenger(settings),
        blobs=overrides.pop("blobs", None) or build_blob_store(settings),
        bus=EventBus(),
        live=overrides.pop("live", None) or build_live_backend(settings),
    )
    if overrides:
        raise TypeError(f"unknown overrides: {sorted(overrides)}")
    return container
