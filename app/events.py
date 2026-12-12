"""In-process event bus feeding the supervisor dashboard over SSE.

Thread-safe publish: HTTP handlers run in worker threads, live calls run on
the event loop, so subscriber queues are fed with call_soon_threadsafe.

Scale-out note: this bus is per process. Durable history (sessions, work
orders, call events, transcripts) lives in SQLite, so a restart loses only
the live stream. A multi-instance deployment would back this with Redis or
Pub/Sub behind the same publish/subscribe interface.
"""
from __future__ import annotations

import asyncio
import threading
import time
from collections import deque
from typing import Any


class EventBus:
    def __init__(self, history: int = 500) -> None:
        self._subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []
        self._history: deque[dict] = deque(maxlen=history)
        self._seq = 0
        self._lock = threading.Lock()

    def publish(self, kind: str, session_id: str = "", **data: Any) -> dict:
        with self._lock:
            self._seq += 1
            event = {**data, "seq": self._seq, "ts": time.time(), "kind": kind,
                     "session_id": session_id or ""}
            self._history.append(event)
            subs = list(self._subs)
        for loop, queue in subs:
            try:
                loop.call_soon_threadsafe(self._offer, loop, queue, event)
            except RuntimeError:  # loop closed: drop the subscriber
                self.unsubscribe(queue)
        return event

    def _offer(self, loop: asyncio.AbstractEventLoop, queue: asyncio.Queue, event: dict) -> None:
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:  # slow consumer: drop it; it reconnects and replays
            self.unsubscribe(queue)

    def replay(self, after_seq: int = 0) -> list[dict]:
        with self._lock:
            return [e for e in self._history if e["seq"] > after_seq]

    @property
    def last_seq(self) -> int:
        return self._seq

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        with self._lock:
            self._subs.append((asyncio.get_running_loop(), queue))
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        with self._lock:
            self._subs = [(lp, q) for lp, q in self._subs if q is not queue]


bus = EventBus()
