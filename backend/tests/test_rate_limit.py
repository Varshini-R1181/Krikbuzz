import app.rate_limit as rate_limit
from app.rate_limit import SlidingWindowRateLimiter


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def test_limiter_prunes_expired_keys_before_admitting_new_keys(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(rate_limit.time, "monotonic", clock)
    limiter = SlidingWindowRateLimiter(max_requests=5, window_seconds=10, max_keys=2)

    assert limiter.allow("old-1")
    assert limiter.allow("old-2")
    assert len(limiter._hits) == 2

    clock.now += 11
    assert limiter.allow("fresh")
    assert list(limiter._hits) == ["fresh"]


def test_key_cap_rejects_new_keys_without_resetting_active_limits(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(rate_limit.time, "monotonic", clock)
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=10, max_keys=2)

    assert limiter.allow("limited")
    assert limiter.allow("limited")
    assert limiter.allow("other")
    assert not limiter.allow("overflow")

    assert limiter.is_limited("limited")
    assert not limiter.allow("limited")
    assert set(limiter._hits) == {"limited", "other"}
