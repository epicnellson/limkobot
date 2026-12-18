"""Cache interfaces: in-memory LRU, Postgres backing and the layered front."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import CacheEntry
from app.services.cache import InMemoryLRUCache, LayeredCache, PostgresCache


@pytest.fixture
def session_factory():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[CacheEntry.__table__])
    factory = sessionmaker(bind=engine)
    try:
        yield factory
    finally:
        engine.dispose()


def test_in_memory_cache_round_trip():
    cache = InMemoryLRUCache()
    assert cache.get("missing") is None

    cache.set("key", {"value": 1})
    assert cache.get("key") == {"value": 1}

    cache.delete("key")
    assert cache.get("key") is None

    cache.set("a", 1)
    cache.clear()
    assert len(cache) == 0


def test_in_memory_cache_evicts_least_recently_used():
    cache = InMemoryLRUCache(max_entries=2)
    cache.set("a", 1)
    cache.set("b", 2)
    cache.get("a")
    cache.set("c", 3)

    assert cache.get("b") is None
    assert cache.get("a") == 1
    assert cache.get("c") == 3


def test_in_memory_cache_expires_entries():
    now = [1000.0]
    cache = InMemoryLRUCache(clock=lambda: now[0])
    cache.set("key", "value", ttl_seconds=10)

    now[0] += 9
    assert cache.get("key") == "value"
    now[0] += 2
    assert cache.get("key") is None


def test_postgres_cache_round_trip(session_factory):
    cache = PostgresCache(session_factory)

    cache.set("key", {"answer": "yes"}, ttl_seconds=60)
    assert cache.get("key") == {"answer": "yes"}

    cache.delete("key")
    assert cache.get("key") is None


def test_postgres_cache_drops_expired_rows(session_factory):
    cache = PostgresCache(session_factory)
    cache.set("key", "value", ttl_seconds=60)

    with session_factory() as db:
        row = db.get(CacheEntry, "key")
        row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()

    assert cache.get("key") is None
    with session_factory() as db:
        assert db.get(CacheEntry, "key") is None


def test_postgres_cache_without_database_is_a_miss():
    cache = PostgresCache()
    assert cache.get("key") is None
    cache.set("key", "value")
    assert cache.get("key") is None


class _RecordingPostgres:
    def __init__(self):
        self.rows = {}
        self.reads = 0

    def get(self, key):
        self.reads += 1
        return self.rows.get(key)

    def set(self, key, value, ttl_seconds=None):
        self.rows[key] = value

    def delete(self, key):
        self.rows.pop(key, None)

    def clear(self):
        self.rows.clear()


def test_layered_cache_reads_memory_first_then_backfills():
    backing = _RecordingPostgres()
    backing.rows["key"] = "shared"
    cache = LayeredCache(postgres=backing, ttl_seconds=60)

    assert cache.get("key") == "shared"
    assert backing.reads == 1
    assert cache.get("key") == "shared"
    assert backing.reads == 1

    cache.set("other", "local")
    assert backing.rows["other"] == "local"

    cache.delete("other")
    assert "other" not in backing.rows
