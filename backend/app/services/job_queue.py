"""Durable inbound-message queue backed by Postgres.

The webhook records each accepted WhatsApp message and its processing job in
one transaction before returning 200. A worker claims jobs with
``FOR UPDATE SKIP LOCKED``, so several Render instances can share the queue
without double processing and a restart never loses a student's message.

Every helper degrades gracefully when no database is configured: the webhook
then processes the message in-process instead of dropping it.
"""

from __future__ import annotations

import logging

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.database import SessionLocal
from app.models import InboundMessage, Job

logger = logging.getLogger(__name__)

KIND_WHATSAPP_MESSAGE = "whatsapp_message"

DEFAULT_MAX_ATTEMPTS = 5
LOCK_TIMEOUT_SECONDS = 180
BACKOFF_BASE_SECONDS = 5
BACKOFF_MAX_SECONDS = 300

_CLAIM_SQL = text(
    """
    UPDATE jobs
    SET status = 'processing',
        attempts = attempts + 1,
        locked_at = now(),
        locked_by = :worker_id,
        updated_at = now()
    WHERE id = (
        SELECT candidate.id
        FROM jobs AS candidate
        WHERE candidate.status = 'pending'
          AND candidate.run_after <= now()
          AND (
              candidate.ordering_key IS NULL
              OR NOT EXISTS (
                  SELECT 1 FROM jobs AS earlier
                  WHERE earlier.ordering_key = candidate.ordering_key
                    AND earlier.status = 'processing'
              )
          )
        ORDER BY candidate.created_at
        FOR UPDATE SKIP LOCKED
        LIMIT 1
    )
    RETURNING id, kind, payload, attempts, max_attempts
    """
)


def database_available() -> bool:
    return SessionLocal is not None


def persist_and_enqueue(
    message_id: str,
    phone_number: str,
    message_type: str,
    payload: dict | None,
    *,
    kind: str = KIND_WHATSAPP_MESSAGE,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> str | None:
    """Record an inbound message and queue its processing job.

    Returns ``"queued"`` when a new job was stored, ``"duplicate"`` when Meta
    redelivered a message id already accepted, and ``None`` when no database is
    configured or the write failed so the caller can fall back to in-process
    handling.
    """
    if SessionLocal is None or not message_id:
        return None

    job_payload = dict(payload or {})
    job_payload.setdefault("message_id", message_id)
    job_payload.setdefault("from_number", phone_number)
    job_payload.setdefault("message_type", message_type or "text")

    try:
        with SessionLocal() as db:
            inbound_result = db.execute(
                pg_insert(InboundMessage)
                .values(
                    message_id=message_id,
                    phone_number=phone_number or "",
                    message_type=message_type or "text",
                    payload=job_payload,
                )
                .on_conflict_do_nothing(index_elements=["message_id"])
            )
            if inbound_result.rowcount == 0:
                db.rollback()
                return "duplicate"

            job_result = db.execute(
                pg_insert(Job)
                .values(
                    kind=kind,
                    payload=job_payload,
                    ordering_key=(phone_number or None) or None,
                    dedupe_key=message_id,
                    max_attempts=max_attempts,
                )
                .on_conflict_do_nothing()
            )
            db.commit()
            if job_result.rowcount == 0:
                return "duplicate"
            return "queued"
    except Exception:  # noqa: BLE001 - a DB hiccup must not drop the message
        logger.exception(
            "Could not persist inbound message id=%s; falling back", message_id
        )
        return None


def claim_next(worker_id: str) -> dict | None:
    """Atomically claim the oldest runnable job, respecting per-sender order."""
    if SessionLocal is None:
        return None
    try:
        with SessionLocal() as db:
            row = db.execute(_CLAIM_SQL, {"worker_id": worker_id}).first()
            db.commit()
    except Exception:  # noqa: BLE001 - polling retries on the next tick
        logger.exception("Job claim failed")
        return None
    if row is None:
        return None
    return {
        "id": str(row.id),
        "kind": row.kind,
        "payload": row.payload or {},
        "attempts": int(row.attempts or 0),
        "max_attempts": int(row.max_attempts or DEFAULT_MAX_ATTEMPTS),
    }


def mark_done(job_id: str) -> None:
    if SessionLocal is None:
        return
    try:
        with SessionLocal() as db:
            db.execute(
                text(
                    "UPDATE jobs SET status = 'done', completed_at = now(), "
                    "updated_at = now(), locked_at = NULL, locked_by = NULL "
                    "WHERE id = :id"
                ),
                {"id": job_id},
            )
            db.commit()
    except Exception:  # noqa: BLE001 - a stuck 'processing' row is recovered later
        logger.exception("Could not mark job %s done", job_id)


def mark_failed(
    job_id: str,
    error: str | None,
    attempts: int,
    max_attempts: int,
) -> str:
    """Reschedule with exponential backoff, or park the job as failed.

    Returns the resulting status: ``"pending"`` (will retry) or ``"failed"``.
    """
    if SessionLocal is None:
        return "failed"
    error_text = (error or "")[:2000]
    attempts = max(int(attempts or 0), 1)
    if attempts >= max(int(max_attempts or DEFAULT_MAX_ATTEMPTS), 1):
        sql = (
            "UPDATE jobs SET status = 'failed', last_error = :error, "
            "completed_at = now(), updated_at = now(), "
            "locked_at = NULL, locked_by = NULL WHERE id = :id"
        )
        params = {"id": job_id, "error": error_text}
        status = "failed"
    else:
        delay = min(BACKOFF_MAX_SECONDS, BACKOFF_BASE_SECONDS * (2 ** (attempts - 1)))
        sql = (
            "UPDATE jobs SET status = 'pending', last_error = :error, "
            "run_after = now() + make_interval(secs => :delay), "
            "updated_at = now(), locked_at = NULL, locked_by = NULL "
            "WHERE id = :id"
        )
        params = {"id": job_id, "error": error_text, "delay": delay}
        status = "pending"
    try:
        with SessionLocal() as db:
            db.execute(text(sql), params)
            db.commit()
    except Exception:  # noqa: BLE001 - stale-lock recovery will retry the row
        logger.exception("Could not record failure for job %s", job_id)
    return status


def recover_stale(lock_timeout_seconds: int = LOCK_TIMEOUT_SECONDS) -> int:
    """Return jobs abandoned by a crashed worker to the pending pool."""
    if SessionLocal is None:
        return 0
    try:
        with SessionLocal() as db:
            result = db.execute(
                text(
                    "UPDATE jobs SET status = 'pending', locked_at = NULL, "
                    "locked_by = NULL, run_after = now(), updated_at = now() "
                    "WHERE status = 'processing' "
                    "AND locked_at < now() - make_interval(secs => :timeout)"
                ),
                {"timeout": lock_timeout_seconds},
            )
            db.commit()
            return int(result.rowcount or 0)
    except Exception:  # noqa: BLE001 - recovery runs again on the next boot
        logger.exception("Stale job recovery failed")
        return 0
