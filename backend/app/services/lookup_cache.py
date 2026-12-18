"""Short-lived in-memory caches for hot student-record lookups.

Roster rows, class-list documents and exam-schedule documents change only when
staff import or upload new files, but they are queried on every relevant
message. Caching snapshots for a couple of minutes removes repeated database
round-trips while explicit invalidation keeps uploads and imports immediate.

Only real SQLAlchemy sessions use the cache; lightweight fake sessions used by
unit tests pass straight through to their own ``query`` implementations.
"""

from __future__ import annotations

from types import SimpleNamespace

from sqlalchemy.orm import Session

from app.services.cache import InMemoryLRUCache

DEFAULT_TTL_SECONDS = 120.0
MAX_ENTRIES = 256

_DOCUMENT_FIELDS = ("id", "title", "content", "category", "updated_at")
_ROSTER_FIELDS = (
    "student_id",
    "registered_phone",
    "full_name",
    "programme",
    "semester",
)


def _new_cache() -> InMemoryLRUCache:
    return InMemoryLRUCache(
        max_entries=MAX_ENTRIES, ttl_seconds=DEFAULT_TTL_SECONDS
    )


_roster_cache = _new_cache()
_academics_cache = _new_cache()
_exam_documents_cache = _new_cache()


def is_real_session(db) -> bool:
    """True only for a genuine SQLAlchemy session (never test doubles)."""
    return db is not None and isinstance(db, Session)


def document_snapshot(document) -> dict:
    return {
        field: getattr(document, field, None) for field in _DOCUMENT_FIELDS
    }


def document_from_snapshot(snapshot: dict) -> SimpleNamespace:
    return SimpleNamespace(**snapshot)


def roster_snapshot(row) -> dict:
    snapshot = {
        field: getattr(row, field, None) for field in _ROSTER_FIELDS
    }
    student_id = snapshot.get("student_id")
    if student_id is not None:
        snapshot["student_id"] = str(student_id)
    return snapshot


def roster_from_snapshot(snapshot: dict) -> SimpleNamespace:
    return SimpleNamespace(**snapshot)


def get_roster(id_number: str):
    return _roster_cache.get(str(id_number))


def set_roster(id_number: str, snapshots: list[dict]) -> None:
    _roster_cache.set(str(id_number), list(snapshots))


def invalidate_roster(id_number: str | None = None) -> None:
    if id_number is None:
        _roster_cache.clear()
    else:
        _roster_cache.delete(str(id_number))


def get_academics(student_id: str):
    return _academics_cache.get(str(student_id))


def set_academics(student_id: str, snapshots: list[dict]) -> None:
    _academics_cache.set(str(student_id), list(snapshots))


def invalidate_academics() -> None:
    _academics_cache.clear()


def get_exam_documents():
    return _exam_documents_cache.get("exam_documents")


def set_exam_documents(snapshots: list[dict]) -> None:
    _exam_documents_cache.set("exam_documents", list(snapshots))


def invalidate_exam_documents() -> None:
    _exam_documents_cache.clear()


def invalidate_all() -> None:
    _roster_cache.clear()
    _academics_cache.clear()
    _exam_documents_cache.clear()


def reset() -> None:
    invalidate_all()
