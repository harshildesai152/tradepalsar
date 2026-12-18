"""In-memory sliding-window rate limiter for auth endpoints.

Single-instance (Render free = 1 process), so an in-process store is sufficient.
For multi-instance later, swap the store for Redis behind the same interface.

Usage:
    limiter = RateLimiter(limit=10, window_seconds=60)
    if not limiter.allow(key):  # key = f"{ip}:{email}" or just ip
        raise HTTPException(429, ...)
"""
from __future__ import annotations

import threading
import time
from collections import deque


class RateLimiter:
    def __init__(self, limit: int, window_seconds: int) -> None:
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """Record a hit for `key`; return False if it exceeds the limit."""
        now = time.monotonic()
        cutoff = now - self.window
        with self._lock:
            dq = self._hits.setdefault(key, deque())
            while dq and dq[0] < cutoff:
                dq.popleft()
            if len(dq) >= self.limit:
                return False
            dq.append(now)
            return True

    def retry_after(self, key: str) -> int:
        """Seconds until the oldest hit for `key` falls out of the window."""
        now = time.monotonic()
        with self._lock:
            dq = self._hits.get(key)
            if not dq:
                return 0
            return max(0, int(self.window - (now - dq[0])) + 1)


def client_ip(request) -> str:
    """Best-effort client IP for rate limiting.

    Render sits behind Cloudflare, which always overwrites CF-Connecting-IP with
    the real client address, so that header can't be faked through the proxy.
    X-Forwarded-For's first entry CAN be set by the client, so it is only a
    fallback. Account protection (lockout, per-email limits) never depends on
    this value.
    """
    headers = request.headers
    for name in ("cf-connecting-ip", "true-client-ip"):
        val = (headers.get(name) or "").strip()
        if val:
            return val
    fwd = headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
