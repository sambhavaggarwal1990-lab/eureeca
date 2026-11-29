"""Small in-process sliding-window rate limiter.

Good enough for a single Render instance. With several instances each keeps its
own counters (limits become per-instance); swap `_hits` for Redis if you scale out.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import settings
from app.core.errors import TooManyRequests

_lock = threading.Lock()
_hits: dict[str, deque[float]] = defaultdict(deque)


def client_ip(request: Request) -> str:
    if settings.TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            # The right-most entry is the one appended by our own trusted proxy;
            # left-most entries can be spoofed by the client.
            return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def reset_rate_limits() -> None:
    with _lock:
        _hits.clear()


def check_rate(key: str, limit: int, window_seconds: int = 60) -> None:
    if not settings.RATE_LIMIT_ENABLED:
        return
    now = time.monotonic()
    with _lock:
        q = _hits[key]
        while q and now - q[0] > window_seconds:
            q.popleft()
        if len(q) >= limit:
            retry = int(window_seconds - (now - q[0])) + 1
            raise TooManyRequests(f"Too many requests. Try again in {retry}s.")
        q.append(now)
        if len(_hits) > 50_000:  # crude memory guard
            for k in [k for k, v in _hits.items() if not v][:10_000]:
                _hits.pop(k, None)


def rate_limit(scope: str, per_minute_attr: str):
    """FastAPI dependency factory: `Depends(rate_limit("login", "AUTH_RATE_LIMIT_PER_MINUTE"))`."""

    def dependency(request: Request) -> None:
        check_rate(f"{scope}:{client_ip(request)}", getattr(settings, per_minute_attr))

    return dependency
