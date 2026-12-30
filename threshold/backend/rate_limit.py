"""In-memory sliding-window rate limiter for anonymous write endpoints.

Per client IP, per process. Good enough for a single-instance demo deploy; a
multi-instance deploy would need a shared store (e.g. Redis).

Client IP: the socket peer address, or the first hop of X-Forwarded-For when
TRUST_PROXY=1 (only behind a proxy that sets that header, otherwise clients
could spoof it).
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Callable, Optional

from fastapi import HTTPException, Request

from config import settings


def client_ip(request: Request) -> str:
    if settings.trust_proxy:
        forwarded = request.headers.get("x-forwarded-for", "")
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


class SlidingWindowLimiter:
    def __init__(
        self,
        limit: "int | Callable[[], int]",
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = limit
        self.window = window_seconds
        self.clock = clock
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    @property
    def limit(self) -> int:
        return int(self._limit() if callable(self._limit) else self._limit)

    def check(self, key: str) -> Optional[int]:
        """Record a hit. Returns None when allowed, else seconds until the next slot frees up."""
        limit = self.limit
        if limit <= 0:
            return None
        now = self.clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self.window:
                hits.popleft()
            if len(hits) >= limit:
                return max(1, math.ceil(self.window - (now - hits[0])))
            hits.append(now)
            # Drop idle keys now and then so memory stays bounded.
            if len(self._hits) > 10_000:
                for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= self.window]:
                    self._hits.pop(k, None)
            return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


# CONTRIBUTE_RATE_LIMIT: max anonymous contributions per client IP per minute (0 disables).
contribute_limiter = SlidingWindowLimiter(limit=lambda: settings.contribute_rate_limit, window_seconds=60.0)


def limit_contributions(request: Request) -> None:
    """FastAPI dependency: 429 with Retry-After when a client exceeds the contribution limit."""
    retry_after = contribute_limiter.check(client_ip(request))
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many contributions from this address. Try again shortly.",
            headers={"Retry-After": str(retry_after)},
        )
