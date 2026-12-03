"""In-process event bus feeding the supervisor console over SSE.

Single-instance by design (see README: deploy with max-instances=1 for a live console).
History is persisted separately in the `sessions` collection.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import Any


class EventBus:
    def __init__(self, history: int = 500) -> None:
        self._subs: set[asyncio.Queue] = set()
        self._history: deque[dict] = deque(maxlen=history)
        self._seq = 0

    def publish(self, kind: str, session_id: str = "", **data: Any) -> dict:
        self._seq += 1
        event = {"seq": self._seq, "ts": time.time(), "kind": kind, "session_id": session_id, **data}
        self._history.append(event)
        for q in list(self._subs):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:  # slow consumer: drop it, it will reconnect and replay
                self._subs.discard(q)
        return event

    def replay(self, after_seq: int = 0) -> list[dict]:
        return [e for e in self._history if e["seq"] > after_seq]

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)
