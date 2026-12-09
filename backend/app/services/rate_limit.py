"""Per-sender inbound rate limiting for the WhatsApp webhook.

Best-effort, in-process protection against message floods and accidental reply
loops. Each Render instance keeps its own counters, so this complements (and
does not replace) platform-level limits and the webhook de-duplication.
"""

import threading
import time

from app.config import settings


class SlidingWindowLimiter:
    """Count hits per key in a fixed window and reject over-limit traffic."""

    def __init__(self, limit: int, window_seconds: float) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        if self.limit <= 0:
            return True

        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            hits = [hit for hit in self._hits.get(key, ()) if hit > cutoff]
            if len(hits) >= self.limit:
                self._hits[key] = hits
                return False
            hits.append(now)
            self._hits[key] = hits
            return True

    def prune(self, cutoff: float | None = None) -> None:
        edge = cutoff if cutoff is not None else time.monotonic() - self.window_seconds
        with self._lock:
            stale = [key for key, hits in self._hits.items() if not hits or hits[-1] <= edge]
            for key in stale:
                self._hits.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


_limiter = SlidingWindowLimiter(0, 60)


def _sync_config() -> tuple[int, float]:
    """Read the current settings so tests and env changes take effect live."""
    limit = int(getattr(settings, "RATE_LIMIT_PER_MINUTE", 0) or 0)
    window = float(getattr(settings, "RATE_LIMIT_WINDOW_SECONDS", 60) or 60)
    if _limiter.limit != limit or _limiter.window_seconds != window:
        _limiter.limit = limit
        _limiter.window_seconds = window
    return limit, window


def allow_inbound(from_number: str) -> bool:
    """Return True when this sender is under the inbound message limit."""
    if not getattr(settings, "RATE_LIMIT_ENABLED", True):
        return True

    limit, _window = _sync_config()
    if limit <= 0:
        return True

    allowed = _limiter.allow(str(from_number))
    _limiter.prune()
    return allowed


def reset() -> None:
    _limiter.reset()
