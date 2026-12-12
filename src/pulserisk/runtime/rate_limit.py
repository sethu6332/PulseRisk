"""In-process sliding-window rate limiter for a single API worker."""

from __future__ import annotations

import math
import threading
import time
from collections import deque


class SlidingWindowRateLimiter:
    """Bound requests per identity and window; use shared storage when scaling out."""

    def __init__(self, *, max_requests: int = 240, window_seconds: float = 60.0):
        if max_requests < 1:
            raise ValueError("max_requests must be at least 1.")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be greater than 0.")
        self.max_requests = max_requests
        self.window_seconds = float(window_seconds)
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, *, now: float | None = None) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds) using a monotonic clock."""
        current = time.monotonic() if now is None else now
        identity = str(key)[:256] or "unknown"
        cutoff = current - self.window_seconds
        with self._lock:
            events = self._events.setdefault(identity, deque())
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= self.max_requests:
                retry_after = max(
                    1,
                    math.ceil(self.window_seconds - (current - events[0])),
                )
                return False, retry_after
            events.append(current)
            if len(self._events) > 10_000:
                for old_key, old_events in list(self._events.items()):
                    if not old_events or current - old_events[-1] > self.window_seconds:
                        self._events.pop(old_key, None)
        return True, 0
