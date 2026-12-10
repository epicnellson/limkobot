import time

import pytest

from app.services import answer_cache


class _Store:
    def __init__(self):
        self.rows = {}


class _FakeSession:
    def __init__(self, store):
        self.store = store

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, model, key):
        return self.store.rows.get(key)

    def add(self, row):
        self.store.rows[row.cache_key] = row

    def commit(self):
        pass

    def close(self):
        pass


@pytest.fixture(autouse=True)
def _reset_prune():
    answer_cache._last_prune = time.monotonic()
    yield


def test_make_key_is_normalized():
    assert answer_cache.make_key("How  much are FEES?") == answer_cache.make_key(
        "how much are fees?"
    )


def test_make_key_depends_on_programme_and_semester():
    base = answer_cache.make_key("fees")
    assert base != answer_cache.make_key("fees", programme="BICT")
    assert base != answer_cache.make_key("fees", semester="1")


def test_cache_is_noop_without_database(monkeypatch):
    monkeypatch.setattr(answer_cache, "SessionLocal", None)

    assert answer_cache.get("fees") is None
    answer_cache.put("fees", "USD 1000")
    answer_cache.clear()


def test_put_then_get_roundtrip(monkeypatch):
    store = _Store()
    monkeypatch.setattr(answer_cache, "SessionLocal", lambda: _FakeSession(store))

    answer_cache.put("How much are fees?", "USD 1000", programme="BICT")

    assert (
        answer_cache.get("how much are   fees?", programme="bict") == "USD 1000"
    )
    assert answer_cache.get("fees", programme="BICT") is None


def test_put_refreshes_existing_answer(monkeypatch):
    store = _Store()
    monkeypatch.setattr(answer_cache, "SessionLocal", lambda: _FakeSession(store))

    answer_cache.put("fees", "old")
    answer_cache.put("fees", "new")

    assert answer_cache.get("fees") == "new"


def test_put_ignores_empty_answer(monkeypatch):
    store = _Store()
    monkeypatch.setattr(answer_cache, "SessionLocal", lambda: _FakeSession(store))

    answer_cache.put("fees", "   ")

    assert store.rows == {}
