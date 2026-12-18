"""Small cache abstraction used across the bot.

``Cache`` is what callers depend on. ``InMemoryLRUCache`` is the per-process
front (also used by RAG retrieval), ``PostgresCache`` is the shared backing
store so every Render instance sees the same entries, and ``LayeredCache``
combines the two (memory first, then Postgres).

Every backend treats failures as a miss: a broken cache must never break a
student reply.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Protocol

from app.database import SessionLocal
from app.models import CacheEntry

logger = logging.getLogger(__name__)


class Cache(Protocol):
    """Minimal key/value cache with optional per-entry expiry."""

    def get(self, key: Any) -> Any | None: ...

    def set(
        self, key: Any, value: Any, ttl_seconds: float | None = None
    ) -> None: ...

    def delete(self, key: Any) -> None: ...

    def clear(self) -> None: ...


class InMemoryLRUCache:
    """Thread-safe LRU cache with optional TTL, bounded by entry count."""

    def __init__(
        self,
        max_entries: int = 512,
        ttl_seconds: float | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.max_entries = max(1, int(max_entries or 1))
        self.ttl_seconds = ttl_seconds
        self._clock = clock or time.monotonic
        self._entries: OrderedDict[Any, tuple[Any, float | None]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: Any, ttl_seconds: float | None = None) -> Any | None:
        now = self._clock()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            value, expires_at = entry
            limit = ttl_seconds if ttl_seconds is not None else None
            if limit is not None and limit <= 0:
                self._entries.pop(key, None)
                return None
            if expires_at is not None and now >= expires_at:
                self._entries.pop(key, None)
                return None
            self._entries.move_to_end(key)
            return value

    def set(
        self, key: Any, value: Any, ttl_seconds: float | None = None
    ) -> None:
        ttl = self.ttl_seconds if ttl_seconds is None else ttl_seconds
        expires_at = None
        if ttl is not None and ttl > 0:
            expires_at = self._clock() + float(ttl)
        with self._lock:
            self._entries[key] = (value, expires_at)
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)

    def delete(self, key: Any) -> None:
        with self._lock:
            self._entries.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _is_expired(expires_at: datetime | None, now: datetime) -> bool:
    edge = _as_utc(expires_at)
    return edge is not None and edge <= now


class PostgresCache:
    """Shared cache backed by the ``cache_entries`` table."""

    def __init__(self, session_factory: Callable[[], Any] | None = None) -> None:
        self._session_factory = session_factory

    def _session(self):
        factory = self._session_factory or SessionLocal
        if factory is None:
            raise RuntimeError("database is not configured")
        return factory()

    def get(self, key: Any) -> Any | None:
        if not isinstance(key, str):
            key = str(key)
        try:
            with self._session() as db:
                row = db.get(CacheEntry, key)
                if row is None:
                    return None
                if _is_expired(row.expires_at, _utcnow()):
                    db.delete(row)
                    db.commit()
                    return None
                return row.value
        except Exception:  # noqa: BLE001 - caching is best-effort
            logger.debug("Cache lookup failed for %s", key, exc_info=True)
            return None

    def set(
        self, key: Any, value: Any, ttl_seconds: float | None = None
    ) -> None:
        if not isinstance(key, str):
            key = str(key)
        try:
            with self._session() as db:
                row = db.get(CacheEntry, key)
                now = _utcnow()
                expires_at = None
                if ttl_seconds is not None and ttl_seconds > 0:
                    expires_at = now + timedelta(seconds=float(ttl_seconds))
                if row is None:
                    db.add(CacheEntry(cache_key=key, value=value, expires_at=expires_at))
                else:
                    row.value = value
                    row.expires_at = expires_at
                    row.created_at = now
                db.commit()
        except Exception:  # noqa: BLE001 - caching is best-effort
            logger.debug("Cache store failed for %s", key, exc_info=True)

    def delete(self, key: Any) -> None:
        if not isinstance(key, str):
            key = str(key)
        try:
            with self._session() as db:
                row = db.get(CacheEntry, key)
                if row is not None:
                    db.delete(row)
                    db.commit()
        except Exception:  # noqa: BLE001 - caching is best-effort
            logger.debug("Cache delete failed for %s", key, exc_info=True)

    def clear(self) -> None:
        try:
            with self._session() as db:
                db.query(CacheEntry).delete(synchronize_session=False)
                db.commit()
        except Exception:  # noqa: BLE001 - caching is best-effort
            logger.debug("Cache clear failed", exc_info=True)


class LayeredCache:
    """In-memory LRU in front of the shared Postgres cache.

    The memory front can serve a value for up to its own TTL after the Postgres
    row expires, so use short TTLs for data that changes.
    """

    def __init__(
        self,
        memory: InMemoryLRUCache | None = None,
        postgres: PostgresCache | None = None,
        ttl_seconds: float | None = None,
    ) -> None:
        self.memory = memory or InMemoryLRUCache()
        self.postgres = postgres or PostgresCache()
        self.ttl_seconds = ttl_seconds

    def get(self, key: Any) -> Any | None:
        value = self.memory.get(key)
        if value is not None:
            return value
        value = self.postgres.get(key)
        if value is not None:
            self.memory.set(key, value, ttl_seconds=self.ttl_seconds)
        return value

    def set(
        self, key: Any, value: Any, ttl_seconds: float | None = None
    ) -> None:
        ttl = self.ttl_seconds if ttl_seconds is None else ttl_seconds
        self.memory.set(key, value, ttl_seconds=ttl)
        self.postgres.set(key, value, ttl_seconds=ttl)

    def delete(self, key: Any) -> None:
        self.memory.delete(key)
        self.postgres.delete(key)

    def clear(self) -> None:
        self.memory.clear()
        self.postgres.clear()
