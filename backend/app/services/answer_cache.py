"""Postgres-backed cache for synthesized RAG answers.

Repeated questions (especially menu taps that map to the same canonical query)
would otherwise re-run retrieval and the Groq call for every student. A cached
answer is keyed by a hash of the normalized query plus the programme and
semester, and is cleared whenever the knowledge base is re-ingested.

Every operation is best-effort: a missing database or a failed write degrades to
"no cache" rather than breaking the reply.
"""

import hashlib
import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError

from app.database import SessionLocal
from app.models import CachedAnswer

logger = logging.getLogger(__name__)

_MAX_AGE_DAYS = 7
_PRUNE_INTERVAL_SECONDS = 3600
_last_prune = 0.0
_prune_lock = threading.Lock()


def _normalize(query: str) -> str:
    return " ".join((query or "").lower().split())


def _clean(value: str | None) -> str:
    return (value or "").strip().lower()


def make_key(query: str, programme: str | None = None, semester: str | None = None) -> str:
    material = "\x1f".join([_normalize(query), _clean(programme), _clean(semester)])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def get(
    query: str, programme: str | None = None, semester: str | None = None
) -> str | None:
    """Return a fresh cached answer, or None on a miss/unavailable database."""
    if SessionLocal is None:
        return None
    key = make_key(query, programme, semester)
    try:
        with SessionLocal() as db:
            row = db.get(CachedAnswer, key)
            if row is None:
                return None
            created = row.created_at
            if created is not None:
                if created.tzinfo is None:
                    created = created.replace(tzinfo=timezone.utc)
                if created < datetime.now(timezone.utc) - timedelta(days=_MAX_AGE_DAYS):
                    return None
            answer = (row.answer or "").strip()
            return answer or None
    except Exception:  # noqa: BLE001 - cache must never break a reply
        logger.debug("Answer cache lookup failed", exc_info=True)
        return None


def put(
    query: str,
    answer: str,
    programme: str | None = None,
    semester: str | None = None,
    intent: str | None = None,
) -> None:
    """Store (or refresh) an answer. No-op for empty answers or no database."""
    if SessionLocal is None:
        return
    text = (answer or "").strip()
    if not text:
        return
    normalized = _normalize(query)
    key = make_key(query, programme, semester)
    try:
        with SessionLocal() as db:
            row = db.get(CachedAnswer, key)
            if row is None:
                db.add(
                    CachedAnswer(
                        cache_key=key,
                        query=normalized,
                        answer=text,
                        intent=intent,
                        programme=programme,
                        semester=semester,
                    )
                )
            else:
                row.query = normalized
                row.answer = text
                row.intent = intent
                row.programme = programme
                row.semester = semester
                row.created_at = datetime.now(timezone.utc)
            db.commit()
    except IntegrityError:
        # A concurrent writer stored the same key first; its answer is as good.
        logger.debug("Answer cache lost an insert race for %s", key)
        return
    except Exception:  # noqa: BLE001 - cache writes are best-effort
        logger.debug("Answer cache store failed", exc_info=True)
        return
    _maybe_prune()


def clear() -> None:
    """Drop every cached answer; called when the knowledge base changes."""
    if SessionLocal is None:
        return
    try:
        with SessionLocal() as db:
            db.query(CachedAnswer).delete(synchronize_session=False)
            db.commit()
        logger.info("Answer cache cleared")
    except Exception:  # noqa: BLE001 - invalidation must not break ingest
        logger.exception("Answer cache clear failed")


def _maybe_prune() -> None:
    global _last_prune
    now = time.monotonic()
    with _prune_lock:
        if now - _last_prune < _PRUNE_INTERVAL_SECONDS:
            return
        _last_prune = now
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(days=_MAX_AGE_DAYS)
        with SessionLocal() as db:
            db.query(CachedAnswer).filter(CachedAnswer.created_at < cutoff).delete(
                synchronize_session=False
            )
            db.commit()
    except Exception:  # noqa: BLE001 - pruning is housekeeping only
        logger.debug("Answer cache prune failed", exc_info=True)
