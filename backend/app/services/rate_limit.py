from __future__ import annotations

import time
from collections import defaultdict, deque


class SlidingWindowRateLimiter:
    """
    Bounded in-memory sliding-window rate limiter.
    Automatically evicts stale keys to avoid unbounded memory growth.
    NOTE: For multi-replica horizontal scaling, swap this behind the same
    `allow(key, max_requests)` interface with Redis INCR/EXPIRE.
    """

    def __init__(self, window_seconds: float = 60.0, max_keys: int = 4096) -> None:
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._last_prune: float = 0.0

    def _prune(self, now: float) -> None:
        if (now - self._last_prune) < (self.window_seconds * 2) and len(self._buckets) < self.max_keys:
            return
        cutoff = now - self.window_seconds
        stale = [k for k, dq in self._buckets.items() if not dq or dq[-1] < cutoff]
        for k in stale:
            self._buckets.pop(k, None)
        # Hard cap if flooded with unique keys
        if len(self._buckets) >= self.max_keys:
            overflow = len(self._buckets) - (self.max_keys // 2)
            for k in list(self._buckets.keys())[:overflow]:
                self._buckets.pop(k, None)
        self._last_prune = now

    def allow(self, key: str, max_requests: int) -> bool:
        now = time.monotonic()
        self._prune(now)
        dq = self._buckets[key]
        cutoff = now - self.window_seconds
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= max_requests:
            return False
        dq.append(now)
        return True
