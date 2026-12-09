"""Lightweight sliding-window rate limiter for public and auth endpoints."""

import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import Request

from .errors import RateLimited


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, key: str, limit: int, window_seconds: int = 60) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                raise RateLimited("Too many requests; please wait a moment and try again")
            q.append(now)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


rate_limiter = SlidingWindowLimiter()


def enforce_rate_limit(bucket: str):
    def _dep(request: Request) -> None:
        settings = request.app.state.settings
        client_ip = request.client.host if request.client else "unknown"
        rate_limiter.check(f"{bucket}:{client_ip}", limit=settings.rate_limit_per_minute, window_seconds=60)

    return _dep
