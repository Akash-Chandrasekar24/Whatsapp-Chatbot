import time
from collections import defaultdict, deque

from app.core.config import settings

PURGE_ABOVE_KEYS = 10_000  # clean out idle keys once this many are tracked


class RateLimiter:
    """Sliding-window limiter kept in memory (one server process, resets on restart)."""

    def __init__(self, limit: int, window_seconds: float = 60) -> None:
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._warned: dict[str, float] = {}

    def allow(self, key: str) -> bool:
        """Record a request and return False if `key` is over the limit."""
        now = time.monotonic()
        if len(self._hits) > PURGE_ABOVE_KEYS:
            self._purge(now)
        hits = self._hits[key]
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        return True

    def should_warn(self, key: str) -> bool:
        """True once per window: lets the caller tell a blocked sender once, then stay silent."""
        now = time.monotonic()
        last = self._warned.get(key)
        if last is not None and now - last < self.window:
            return False
        self._warned[key] = now
        return True

    def _purge(self, now: float) -> None:
        for key in [k for k, hits in self._hits.items() if not hits or now - hits[-1] >= self.window]:
            del self._hits[key]
        for key in [k for k, at in self._warned.items() if now - at >= self.window]:
            del self._warned[key]


# One phone number = one employee, so one limiter per WhatsApp number covers everyone.
sender_rate_limiter = RateLimiter(settings.rate_limit_per_minute)
