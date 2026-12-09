"""In-process sliding-window rate limiting.

State lives in this process's memory. That is correct for the current
deployment (one Render instance); with several instances each one counts on
its own, so the effective limit multiplies by the instance count. Move the
counters to Redis or Postgres before scaling out.
"""

from __future__ import annotations

import threading
import time
from collections import deque

from fastapi import HTTPException, Request, status

from utils.config import settings

_REGISTRY: list["SlidingWindowLimiter"] = []


class SlidingWindowLimiter:
    """Allows at most ``limit`` hits per key within ``window_s`` seconds."""

    def __init__(self, *, limit: int, window_s: float, max_keys: int = 50_000):
        self.limit = limit
        self.window_s = window_s
        self._max_keys = max_keys
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        _REGISTRY.append(self)

    def _prune(self, key: str, now: float) -> deque[float]:
        hits = self._hits.get(key)
        if hits is None:
            if len(self._hits) >= self._max_keys:
                self._evict(now)
            hits = self._hits[key] = deque()
        while hits and now - hits[0] >= self.window_s:
            hits.popleft()
        return hits

    def _evict(self, now: float) -> None:
        # Drop keys whose window has passed; if that frees nothing, drop the
        # oldest half. Bounds memory under a flood of unique keys.
        stale = [key for key, hits in self._hits.items() if not hits or now - hits[-1] >= self.window_s]
        for key in stale:
            del self._hits[key]
        if len(self._hits) >= self._max_keys:
            for key in list(self._hits)[: self._max_keys // 2]:
                del self._hits[key]

    def retry_after(self, key: str) -> float | None:
        """Seconds until ``key`` may try again, or None if it may now."""
        if self.limit <= 0:
            return None
        now = time.monotonic()
        with self._lock:
            hits = self._prune(key, now)
            if len(hits) < self.limit:
                return None
            return max(0.0, self.window_s - (now - hits[0]))

    def hit(self, key: str) -> None:
        if self.limit <= 0:
            return
        now = time.monotonic()
        with self._lock:
            self._prune(key, now).append(now)

    def check_and_hit(self, key: str) -> float | None:
        """Records a hit unless over the limit; returns the wait if over."""
        if self.limit <= 0:
            return None
        now = time.monotonic()
        with self._lock:
            hits = self._prune(key, now)
            if len(hits) >= self.limit:
                return max(0.0, self.window_s - (now - hits[0]))
            hits.append(now)
            return None

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


def reset_all() -> None:
    """Clears every limiter (tests)."""
    for limiter in _REGISTRY:
        limiter.clear()


def client_ip(request: Request) -> str:
    """The caller's address. X-Forwarded-For is only honoured when a trusted
    proxy sets it, and then only its right-most entry (the one the proxy
    appended): everything to its left is whatever the client chose to send."""
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
        if hops:
            return hops[-1]
    return request.client.host if request.client else "unknown"


def too_many(retry_after: float, detail: str = "Too many attempts. Try again later.") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=detail,
        headers={"Retry-After": str(max(1, int(retry_after + 0.999)))},
    )
