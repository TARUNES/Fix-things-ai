"""Shared helpers: build an app on a copy of the indexed store and drive its WebSocket."""

from __future__ import annotations

import copy
import json
import struct

from fastapi.testclient import TestClient

from app.adapters.messaging import LogMessenger
from app.container import build_container
from app.domain.store import MemoryStore
from app.main import create_app
from app.retrieval.models import HashEmbedder
from app.voice.fake_live import FakeLiveBackend
from tests.conftest import make_settings


def make_world(indexed_store, script=None, **settings_kw):
    store = MemoryStore()
    store._data = copy.deepcopy(indexed_store._data)
    messenger = LogMessenger()
    live = FakeLiveBackend(script)
    settings = make_settings(supervisor_contact="+919000000099", **settings_kw)
    container = build_container(settings, store=store, embedder=HashEmbedder(),
                                messenger=messenger, live=live)
    app = create_app(settings, container)
    return app, container, store, messenger, live


def loud_pcm(ms: int = 40, amp: int = 4000) -> bytes:
    n = 16 * ms
    return struct.pack(f"<{n}h", *([amp, -amp] * (n // 2)))


class Call:
    """Thin helper over a TestClient WebSocket that collects JSON events and audio frames."""

    def __init__(self, client: TestClient, resume: str | None = None, pair: str | None = None):
        body = {k: v for k, v in (("resume", resume), ("pair", pair)) if v}
        self.session = client.post("/api/session", json=body).json()
        self.ws_cm = client.websocket_connect(f"/ws/call?token={self.session['token']}")
        self.events: list[dict] = []
        self.audio_frames = 0

    def __enter__(self):
        self.ws = self.ws_cm.__enter__()
        self.until(lambda e: e["type"] == "ready")
        return self

    def __exit__(self, *exc):
        return self.ws_cm.__exit__(*exc)

    def send_text(self, text: str) -> None:
        self.ws.send_text(json.dumps({"type": "text", "text": text}))

    def send(self, **msg) -> None:
        self.ws.send_text(json.dumps(msg))

    def until(self, pred, max_messages: int = 200) -> dict:
        """Read messages until one matches; raises AssertionError if none does."""
        for _ in range(max_messages):
            msg = self.ws.receive()
            if msg["type"] == "websocket.close":
                raise AssertionError(f"socket closed; events={self.kinds()}")
            if msg.get("bytes") is not None:
                self.audio_frames += 1
                continue
            ev = json.loads(msg["text"])
            self.events.append(ev)
            if pred(ev):
                return ev
        raise AssertionError(f"expected event not seen; got {self.kinds()}")

    def kinds(self) -> list[str]:
        return [e["type"] for e in self.events]

    def of(self, kind: str) -> list[dict]:
        return [e for e in self.events if e["type"] == kind]

    def agent_said(self) -> str:
        return " ".join(e["text"] for e in self.events
                        if e["type"] == "caption" and e["role"] == "agent")
