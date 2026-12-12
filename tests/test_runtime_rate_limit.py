from pulserisk.runtime.rate_limit import SlidingWindowRateLimiter


def test_sliding_window_allows_limit_then_returns_retry_after():
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=10)
    assert limiter.allow("analyst-1", now=100) == (True, 0)
    assert limiter.allow("analyst-1", now=101) == (True, 0)
    allowed, retry_after = limiter.allow("analyst-1", now=102)
    assert allowed is False
    assert retry_after == 8


def test_sliding_window_expires_old_requests():
    limiter = SlidingWindowRateLimiter(max_requests=1, window_seconds=5)
    assert limiter.allow("analyst-1", now=10) == (True, 0)
    assert limiter.allow("analyst-1", now=14) == (False, 1)
    assert limiter.allow("analyst-1", now=15.1) == (True, 0)


def test_sliding_window_isolated_by_identity():
    limiter = SlidingWindowRateLimiter(max_requests=1, window_seconds=60)
    assert limiter.allow("analyst-1", now=1) == (True, 0)
    assert limiter.allow("analyst-2", now=1) == (True, 0)


def test_sliding_window_rejects_invalid_configuration():
    import pytest
    with pytest.raises(ValueError):
        SlidingWindowRateLimiter(max_requests=0)
    with pytest.raises(ValueError):
        SlidingWindowRateLimiter(window_seconds=0)
