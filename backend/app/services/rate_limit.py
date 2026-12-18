"""Per-sender inbound rate limiting for the WhatsApp webhook.

The limiter counts messages in process memory and, when a database is
configured, also in a shared ``rate_limit_hits`` table so every Render instance
sees the same window. The database check is best-effort: a hiccup allows the
message instead of dropping a student's traffic.
"""

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Protocol

from sqlalchemy import func, text

from app.config import settings
from app.database import SessionLocal, engine
from app.models import RateLimitHit

logger = logging.getLogger(__name__)

_PRUNE_EVERY = 200
_prune_counter = 0


class RateLimiter(Protocol):
    """Decides whether a key is still inside its rate-limit window."""

    def allow(self, key: str) -> bool: ...

    def reset(self) -> None: ...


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


class PostgresRateLimiter:
    """Count hits per sender in the shared ``rate_limit_hits`` table.

    Returns None when the database is unavailable or errors so the caller can
    fail open. ``SessionLocal``/``engine`` are read from the module at call time
    so a late database init or a test double is picked up live.
    """

    def allow(self, sender: str, limit: int, window_seconds: float) -> bool | None:
        if SessionLocal is None:
            return None
        global _prune_counter
        try:
            with SessionLocal() as db:
                # Serialise counting per sender so two instances cannot both pass
                # the last slot of the window. Postgres advisory locks release
                # with the transaction; other backends simply skip the lock.
                if engine is not None and engine.dialect.name == "postgresql":
                    db.execute(
                        text("SELECT pg_advisory_xact_lock(hashtext(:sender))"),
                        {"sender": sender},
                    )
                _prune_counter += 1
                if _prune_counter % _PRUNE_EVERY == 0:
                    _prune_old_hits(db, window_seconds)
                cutoff = datetime.now(timezone.utc) - timedelta(seconds=window_seconds)
                recent = (
                    db.query(func.count(RateLimitHit.id))
                    .filter(
                        RateLimitHit.sender == sender,
                        RateLimitHit.created_at > cutoff,
                    )
                    .scalar()
                    or 0
                )
                if recent >= limit:
                    db.commit()
                    return False
                db.add(RateLimitHit(sender=sender))
                db.commit()
                return True
        except Exception:  # noqa: BLE001 - a DB hiccup must not drop messages
            logger.warning(
                "Shared rate-limit check failed for %s; allowing", sender, exc_info=True
            )
            return None

    def reset(self) -> None:
        return None


_limiter = SlidingWindowLimiter(0, 60)
_shared_limiter = PostgresRateLimiter()


def _sync_config() -> tuple[int, float]:
    """Read the current settings so tests and env changes take effect live."""
    limit = int(getattr(settings, "RATE_LIMIT_PER_MINUTE", 0) or 0)
    window = float(getattr(settings, "RATE_LIMIT_WINDOW_SECONDS", 60) or 60)
    if _limiter.limit != limit or _limiter.window_seconds != window:
        _limiter.limit = limit
        _limiter.window_seconds = window
    return limit, window


def _prune_old_hits(db, window_seconds: float) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=window_seconds)
    db.query(RateLimitHit).filter(RateLimitHit.created_at < cutoff).delete(
        synchronize_session=False
    )


def _allow_shared(sender: str, limit: int, window_seconds: float) -> bool | None:
    """Count this sender's window across instances, or None when unavailable."""
    return _shared_limiter.allow(sender, limit, window_seconds)


def allow_inbound(from_number: str) -> bool:
    """Return True when this sender is under the inbound message limit."""
    if not getattr(settings, "RATE_LIMIT_ENABLED", True):
        return True

    limit, window = _sync_config()
    if limit <= 0:
        return True

    sender = str(from_number)
    # Reject a known flood before touching the database.
    if not _limiter.allow(sender):
        return False
    _limiter.prune()

    shared = _allow_shared(sender, limit, window)
    return True if shared is None else shared


def reset() -> None:
    _limiter.reset()
