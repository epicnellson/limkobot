"""Tests for the short-lived lookup caches and single-session quick_reply."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.services import (
    chat_store,
    class_lookup,
    exam_lookup,
    identity_import,
    ingest_service,
    lookup_cache,
    reply_engine,
    verification,
)


class _CountingSession(Session):
    def __init__(self):
        super().__init__()
        self.queries = 0

    def query(self, *_args):
        self.queries += 1
        raise RuntimeError("query should not be called on a cache hit")


def _document(**overrides):
    snapshot = {
        "id": "doc-1",
        "title": "Exam timetable",
        "content": "CLASS: BSEM 3101/ Semester 5\n905004365 Moses Bangura",
        "category": "Academics",
        "updated_at": None,
    }
    snapshot.update(overrides)
    return snapshot


def setup_function():
    lookup_cache.reset()


def test_academics_documents_are_served_from_cache_until_invalidated():
    session = _CountingSession()
    lookup_cache.set_academics("905004365", [_document()])

    docs = class_lookup._documents_for(session, "905004365")

    assert [doc.content for doc in docs] == [
        "CLASS: BSEM 3101/ Semester 5\n905004365 Moses Bangura"
    ]
    assert session.queries == 0

    ingest_service.invalidate_knowledge_caches()
    assert lookup_cache.get_academics("905004365") is None
    assert class_lookup._documents_for(session, "905004365") == []
    assert session.queries == 1


def test_exam_schedule_documents_are_served_from_cache_until_invalidated():
    session = _CountingSession()
    lookup_cache.set_exam_documents([_document(title="Final exam timetable")])

    docs = exam_lookup._schedule_documents(session)

    assert [doc.title for doc in docs] == ["Final exam timetable"]
    assert session.queries == 0

    ingest_service.invalidate_knowledge_caches()
    assert lookup_cache.get_exam_documents() is None
    assert exam_lookup._schedule_documents(session) == []
    assert session.queries == 1


def test_roster_lookup_uses_cache_and_respects_exclude():
    session = _CountingSession()
    lookup_cache.set_roster(
        "905004365",
        [
            {
                "student_id": "10",
                "registered_phone": "+23276123456",
                "full_name": "Moses Bangura",
                "programme": "Business Management",
                "semester": "5",
            }
        ],
    )

    row = verification._roster_row(session, "905004365")
    assert row.registered_phone == "+23276123456"
    assert session.queries == 0

    excluded = type("Student", (), {"student_id": "10"})()
    assert verification._roster_row(session, "905004365", exclude=excluded) is None
    assert session.queries == 0

    lookup_cache.invalidate_roster()
    assert verification._roster_row(session, "905004365") is None
    assert session.queries == 1


def test_student_semester_reuses_cached_academics_documents():
    session = _CountingSession()
    lookup_cache.set_academics("905004365", [_document()])

    semester = exam_lookup._student_semester(
        session, type("Student", (), {"id_number": "905004365"})()
    )

    assert semester == "5"
    assert session.queries == 0


def test_quick_reply_new_student_uses_a_single_session(monkeypatch):
    phone = "155501234567"
    with chat_store._known_lock:
        chat_store._known_numbers.discard(phone)
    calls = []

    class _Session:
        def commit(self):
            pass

        def rollback(self):
            pass

        def close(self):
            pass

    def session_factory():
        calls.append("session")
        return _Session()

    monkeypatch.setattr(chat_store, "database_available", lambda: True)
    monkeypatch.setattr(chat_store, "SessionLocal", session_factory)
    monkeypatch.setattr(
        chat_store, "_get_or_create_student", lambda _db, _phone: (object(), True)
    )
    remembered = []
    monkeypatch.setattr(
        chat_store,
        "_remember_turn",
        lambda *args, **kwargs: remembered.append((args, kwargs)),
    )

    reply = chat_store.quick_reply(phone, "hello")

    assert reply == (reply_engine.WELCOME_TEXT, "welcome", "welcome")
    assert len(calls) == 1
    assert remembered and remembered[0][1].get("new_student") is True
    assert phone in chat_store._known_numbers


def test_identity_import_invalidates_cached_roster(monkeypatch):
    lookup_cache.set_roster(
        "905004365",
        [{"student_id": "10", "registered_phone": "+23276123456"}],
    )
    monkeypatch.setattr(identity_import, "parse_file", lambda *_a, **_k: object())
    monkeypatch.setattr(
        identity_import,
        "plan_import",
        lambda *_a, **_k: {
            "total_rows": 1,
            "matched": 1,
            "updated": 1,
            "created": 0,
            "unchanged": 0,
            "skipped": 0,
            "conflicts": 0,
        },
    )

    class _Session:
        def add(self, _obj):
            pass

        def commit(self):
            pass

    identity_import.run_import(_Session(), b"x", dry_run=False, filename="r.csv")

    assert lookup_cache.get_roster("905004365") is None
