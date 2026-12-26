"""Synchronous in-memory sliding-window rate limiter safe under parallel asyncio calls."""

from __future__ import annotations

import time
from collections import defaultdict, deque


class SlidingWindowRateLimiter:
    def __init__(self, max_requests: int, window_seconds: float) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        """Check and record a hit atomically (no await between check and append)."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        bucket = self._hits[key]

        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= self.max_requests:
            return False

        bucket.append(now)
        return True

    def is_limited(self, key: str) -> bool:
        """Check whether `key` is currently at its limit without recording a hit."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        bucket = self._hits[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        return len(bucket) >= self.max_requests


def read_client_ip(headers, client) -> str:
    """Read client IP behind Render's reverse proxy (rightmost X-Forwarded-For entry)."""
    forwarded = headers.get("x-forwarded-for", "")
    if forwarded:
        parts = [part.strip() for part in forwarded.split(",") if part.strip()]
        if parts:
            return parts[-1]
    return client.host if client else "unknown"
