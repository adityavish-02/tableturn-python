"""In-memory post-commit real-time event broker for Server-Sent Events (SSE). No FastAPI imports."""

from __future__ import annotations

import asyncio
import json
import threading
from collections import deque
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class RealtimeEvent:
    id: int
    event: str
    party_id: str | None = None
    guest_code: str | None = None
    table: str | None = None
    state: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def staff_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"id": self.id, "event": self.event}
        if self.party_id:
            payload["party_id"] = self.party_id
        if self.table:
            payload["table"] = self.table
        if self.state:
            payload["state"] = self.state
        if self.extra:
            payload.update(self.extra)
        return payload

    def guest_payload(self, viewer_code: str) -> dict[str, Any] | None:
        if self.guest_code and self.guest_code.upper() == viewer_code.upper():
            payload: dict[str, Any] = {
                "id": self.id,
                "event": self.event,
                "party_id": self.party_id,
                "guest_code": viewer_code.upper(),
            }
            if self.table:
                payload["table"] = self.table
            if self.state:
                payload["state"] = self.state
            return payload
        if self.event in {"joined", "assigned", "seated", "cancelled", "no_show", "settings_changed"}:
            return {"id": self.id, "event": "queue_updated"}
        return None


def format_sse(event_id: int | None, event_name: str, data: dict[str, Any]) -> str:
    lines: list[str] = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event_name}")
    lines.append(f"data: {json.dumps(data, separators=(',', ':'))}")
    return "\n".join(lines) + "\n\n"


@dataclass(slots=True)
class Subscription:
    sub_id: int
    queue: asyncio.Queue[RealtimeEvent]
    loop: asyncio.AbstractEventLoop
    guest_code: str | None = None


class RealtimeBroker:
    """Thread-safe single-instance pub/sub broker with bounded replay history."""

    def __init__(self, history_size: int = 200) -> None:
        self._lock = threading.Lock()
        self._seq = 0
        self._next_sub_id = 0
        self._history: deque[RealtimeEvent] = deque(maxlen=history_size)
        self._subscribers: dict[int, Subscription] = {}

    def publish(
        self,
        event: str,
        *,
        party_id: str | None = None,
        guest_code: str | None = None,
        table: str | None = None,
        state: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> RealtimeEvent:
        with self._lock:
            self._seq += 1
            msg = RealtimeEvent(
                id=self._seq,
                event=event,
                party_id=party_id,
                guest_code=guest_code,
                table=table,
                state=state,
                extra=dict(extra or {}),
            )
            self._history.append(msg)
            subs = list(self._subscribers.values())

        for sub in subs:
            try:
                sub.loop.call_soon_threadsafe(sub.queue.put_nowait, msg)
            except RuntimeError:
                self.unsubscribe(sub.sub_id)
        return msg

    def subscribe(
        self,
        *,
        guest_code: str | None = None,
        last_event_id: int | None = None,
    ) -> tuple[Subscription, list[RealtimeEvent]]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[RealtimeEvent] = asyncio.Queue()
        with self._lock:
            self._next_sub_id += 1
            sub = Subscription(sub_id=self._next_sub_id, queue=queue, loop=loop, guest_code=guest_code)
            self._subscribers[sub.sub_id] = sub
            replay = [ev for ev in self._history if last_event_id is not None and ev.id > last_event_id]
        return sub, replay

    def unsubscribe(self, sub_id: int) -> None:
        with self._lock:
            self._subscribers.pop(sub_id, None)


broker = RealtimeBroker()
