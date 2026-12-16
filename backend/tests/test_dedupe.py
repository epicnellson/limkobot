import time

import pytest
from sqlalchemy.exc import IntegrityError

from app.services import dedupe


@pytest.fixture(autouse=True)
def _reset():
    dedupe.reset_dedupe()
    dedupe._last_prune = time.monotonic()
    yield
    dedupe.reset_dedupe()


class _FakeSession:
    def __init__(self, fail=None):
        self.fail = fail

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def add(self, obj):
        pass

    def commit(self):
        if self.fail == "integrity":
            raise IntegrityError("insert", {}, Exception("duplicate"))
        if self.fail == "boom":
            raise RuntimeError("db down")

    def close(self):
        pass


def test_claim_inbound_dedupes_in_memory(monkeypatch):
    monkeypatch.setattr(dedupe, "SessionLocal", None)

    assert dedupe.claim_inbound("wamid.1", "1555") is True
    assert dedupe.claim_inbound("wamid.1", "1555") is False
    assert dedupe.claim_inbound("wamid.2", "1555") is True


def test_claim_inbound_conflict_is_duplicate(monkeypatch):
    monkeypatch.setattr(dedupe, "SessionLocal", lambda: _FakeSession("integrity"))

    assert dedupe.claim_inbound("wamid.x", "1555") is False


def test_claim_inbound_db_error_allows_message(monkeypatch):
    monkeypatch.setattr(dedupe, "SessionLocal", lambda: _FakeSession("boom"))

    assert dedupe.claim_inbound("wamid.y", "1555") is True


def test_claim_outbound_conflict_blocks_send(monkeypatch):
    monkeypatch.setattr(dedupe, "SessionLocal", lambda: _FakeSession("integrity"))

    assert dedupe.claim_outbound("wamid.x", "1555") is False


def test_claim_outbound_new_allows_send(monkeypatch):
    monkeypatch.setattr(dedupe, "SessionLocal", lambda: _FakeSession())

    assert dedupe.claim_outbound("wamid.x", "1555") is True


def test_claim_outbound_dedupes_in_memory_after_db_failure(monkeypatch):
    monkeypatch.setattr(dedupe, "SessionLocal", lambda: _FakeSession("boom"))

    assert dedupe.claim_outbound("wamid.z", "1555") is True
    assert dedupe.claim_outbound("wamid.z", "1555") is False


def test_claim_without_message_id_allows(monkeypatch):
    monkeypatch.setattr(dedupe, "SessionLocal", None)

    assert dedupe.claim_inbound("") is True
    assert dedupe.claim_outbound("") is True


def test_claim_recent_text_dedupes_consecutive_identical_messages():
    assert dedupe.claim_recent_text("1555", "hi") is True
    assert dedupe.claim_recent_text("1555", "HI!") is False
    assert dedupe.claim_recent_text("1555", "hi again") is True


def test_claim_recent_text_allows_after_an_intervening_message():
    assert dedupe.claim_recent_text("1555", "hi") is True
    assert dedupe.claim_recent_text("1555", "fees") is True
    assert dedupe.claim_recent_text("1555", "hi") is True


def test_claim_recent_text_is_per_sender():
    assert dedupe.claim_recent_text("1555", "hi") is True
    assert dedupe.claim_recent_text("1666", "hi") is True


def test_claim_recent_text_allows_after_window_expires():
    assert dedupe.claim_recent_text("1555", "hi", window_seconds=60) is True
    key, first_at = dedupe._recent_texts["1555"]
    dedupe._recent_texts["1555"] = (key, first_at - 120)
    assert dedupe.claim_recent_text("1555", "hi", window_seconds=60) is True


def test_claim_recent_text_ignores_empty_or_missing_sender():
    assert dedupe.claim_recent_text("", "hi") is True
    assert dedupe.claim_recent_text("1555", "   ") is True
    assert dedupe.claim_recent_text("1555", "hi", window_seconds=0) is True
