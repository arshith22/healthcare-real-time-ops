"""Thread-safe Server-Sent Events (SSE) EventBus for real-time dashboard updates."""

from __future__ import annotations

import json
import queue
import threading
from typing import Any

from .db import utc_now_iso


class EventBus:
    """In-memory pub/sub queue broadcaster for connected SSE clients."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: set[queue.Queue[str]] = set()
        self._seq = 0

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=128)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            self._subscribers.discard(q)

    def publish(self, event_type: str, payload: dict[str, Any] | None = None) -> int:
        with self._lock:
            self._seq += 1
            seq = self._seq
            subs = list(self._subscribers)

        envelope = {
            "seq": seq,
            "event": event_type,
            "timestamp": utc_now_iso(),
            "data": payload or {},
        }
        formatted = f"id: {seq}\nevent: {event_type}\ndata: {json.dumps(envelope)}\n\n"
        dead: list[queue.Queue[str]] = []
        for q in subs:
            try:
                q.put_nowait(formatted)
            except queue.Full:
                dead.append(q)
        if dead:
            with self._lock:
                for q in dead:
                    self._subscribers.discard(q)
        return seq

    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)


EVENT_BUS = EventBus()
