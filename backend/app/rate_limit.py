"""Synchronous in-memory sliding-window rate limiter safe under parallel asyncio calls."""

from __future__ import annotations

import time
from collections import deque


class SlidingWindowRateLimiter:
    def __init__(
        self, max_requests: int, window_seconds: float, max_keys: int = 10_000
    ) -> None:
        if max_keys < 1:
            raise ValueError("max_keys must be at least 1")
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._hits: dict[str, deque[float]] = {}

    def _prune_expired(self, now: float) -> None:
        cutoff = now - self.window_seconds
        expired = []
        for key, bucket in self._hits.items():
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if not bucket:
                expired.append(key)
        for key in expired:
            del self._hits[key]

    def allow(self, key: str) -> bool:
        """Check and record a hit atomically (no await between check and append)."""
        now = time.monotonic()
        self._prune_expired(now)
        bucket = self._hits.get(key)
        if bucket is None:
            if len(self._hits) >= self.max_keys:
                return False
            bucket = self._hits[key] = deque()

        if len(bucket) >= self.max_requests:
            return False

        bucket.append(now)
        return True

    def is_limited(self, key: str) -> bool:
        """Check whether `key` is currently at its limit without recording a hit."""
        now = time.monotonic()
        self._prune_expired(now)
        bucket = self._hits.get(key)
        return bucket is not None and len(bucket) >= self.max_requests


def read_client_ip(headers, client) -> str:
    """Read client IP behind Render's reverse proxy (rightmost X-Forwarded-For entry)."""
    forwarded = headers.get("x-forwarded-for", "")
    if forwarded:
        parts = [part.strip() for part in forwarded.split(",") if part.strip()]
        if parts:
            return parts[-1]
    return client.host if client else "unknown"
