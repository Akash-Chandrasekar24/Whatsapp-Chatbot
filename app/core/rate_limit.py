import time
from collections import defaultdict, deque

from app.core.config import settings


class RateLimiter:
    """Sliding-window limiter kept in memory (one server process, resets on restart)."""

    def __init__(self, limit: int, window_seconds: float = 60) -> None:
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        """Record a request and return False if `key` is over the limit."""
        now = time.monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        return True

    def retry_after(self, key: str) -> int:
        """Seconds until the oldest hit leaves the window."""
        hits = self._hits[key]
        if not hits:
            return 0
        return max(1, int(self.window - (time.monotonic() - hits[0])) + 1)


chat_rate_limiter = RateLimiter(settings.rate_limit_per_minute)
