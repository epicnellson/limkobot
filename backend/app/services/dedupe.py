"""Durable, cross-restart dedupe for WhatsApp webhooks and replies.

Meta retries a webhook for up to seven days whenever it does not receive a 2xx.
The in-memory TTL cache only covers a single process, so it is backed by two
Postgres tables:

* ``seen_messages`` claims an inbound message id once, so a retried delivery is
  recognised even after a restart.
* ``outbound_replies`` claims the send for that id, so a concurrent worker (or
  a retry that slipped past the inbound claim) cannot answer twice.

Both fall back to the in-memory cache and then to "allow" when no database is
configured or a write fails, so the bot never drops a student's message because
of a database hiccup.
"""

import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError

from app.database import SessionLocal
from app.models import OutboundReply, SeenMessage

logger = logging.getLogger(__name__)

_SEEN_TTL_SECONDS = 600
_seen: dict[str, float] = {}
_seen_lock = threading.Lock()

# In-process guard for the outbound claim. The database table is authoritative
# across workers, but when that write fails we allow the send; remembering it
# here stops a retry storm from sending the same reply several times.
_outbound: dict[str, float] = {}
_outbound_lock = threading.Lock()
_OUTBOUND_TTL_SECONDS = 600

# Meta retries for up to seven days; keep rows a little longer before pruning.
_RETENTION_DAYS = 8
_PRUNE_INTERVAL_SECONDS = 3600
_last_prune = 0.0
_prune_lock = threading.Lock()

# Students sometimes tap send twice, producing two messages with distinct
# WhatsApp ids but identical text seconds apart. Collapse that into one reply.
DUPLICATE_TEXT_TTL_SECONDS = 15.0
_recent_texts: dict[str, tuple[str, float]] = {}
_recent_texts_lock = threading.Lock()
_TEXT_PUNCTUATION_RE = re.compile(r"[^\w\s]", re.UNICODE)


def reset_dedupe() -> None:
    with _seen_lock:
        _seen.clear()
    with _outbound_lock:
        _outbound.clear()
    with _recent_texts_lock:
        _recent_texts.clear()


def _remember(message_id: str) -> None:
    now = time.monotonic()
    with _seen_lock:
        stale = [k for k, seen_at in _seen.items() if now - seen_at > _SEEN_TTL_SECONDS]
        for key in stale:
            _seen.pop(key, None)
        _seen[message_id] = now


def _seen_recently(message_id: str) -> bool:
    now = time.monotonic()
    with _seen_lock:
        seen_at = _seen.get(message_id)
        if seen_at is None:
            return False
        if now - seen_at > _SEEN_TTL_SECONDS:
            _seen.pop(message_id, None)
            return False
        return True


def _maybe_prune(model) -> None:
    """Delete claims older than the retry window, at most once an hour."""
    global _last_prune
    now = time.monotonic()
    with _prune_lock:
        if now - _last_prune < _PRUNE_INTERVAL_SECONDS:
            return
        _last_prune = now
    try:
        column = model.received_at if model is SeenMessage else model.created_at
        cutoff = datetime.now(timezone.utc) - timedelta(days=_RETENTION_DAYS)
        with SessionLocal() as db:
            db.query(model).filter(column < cutoff).delete(synchronize_session=False)
            db.commit()
    except Exception:  # noqa: BLE001 - pruning is housekeeping only
        logger.debug("Dedupe prune failed", exc_info=True)


def _claim(model, message_id: str, phone_number: str | None) -> bool:
    """Return True when this caller won the claim and may proceed."""
    if SessionLocal is None:
        return True
    try:
        with SessionLocal() as db:
            db.add(model(message_id=message_id, phone_number=phone_number))
            db.commit()
    except IntegrityError:
        return False
    except Exception:  # noqa: BLE001 - a DB hiccup must not drop messages
        logger.exception("Dedupe claim failed for %s; allowing", message_id)
        return True
    _maybe_prune(model)
    return True


def _remember_outbound(message_id: str) -> None:
    now = time.monotonic()
    with _outbound_lock:
        stale = [k for k, at in _outbound.items() if now - at > _OUTBOUND_TTL_SECONDS]
        for key in stale:
            _outbound.pop(key, None)
        _outbound[message_id] = now


def _outbound_recently(message_id: str) -> bool:
    now = time.monotonic()
    with _outbound_lock:
        at = _outbound.get(message_id)
        if at is None:
            return False
        if now - at > _OUTBOUND_TTL_SECONDS:
            _outbound.pop(message_id, None)
            return False
        return True


def claim_inbound(message_id: str, phone_number: str | None = None) -> bool:
    """Claim an inbound message id once. Returns False for a duplicate delivery."""
    if not message_id:
        return True
    if _seen_recently(message_id):
        return False
    claimed = _claim(SeenMessage, message_id, phone_number)
    _remember(message_id)
    return claimed


def claim_outbound(message_id: str, phone_number: str | None = None) -> bool:
    """Claim the reply for an inbound message id before sending. False = already sent."""
    if not message_id:
        return True
    if _outbound_recently(message_id):
        return False
    claimed = _claim(OutboundReply, message_id, phone_number)
    if claimed:
        _remember_outbound(message_id)
    return claimed


def _normalise_content(text: str) -> str:
    stripped = _TEXT_PUNCTUATION_RE.sub(" ", (text or "").lower())
    return " ".join(stripped.split())


def claim_recent_text(
    phone_number: str | None,
    message_text: str,
    window_seconds: float | None = None,
) -> bool:
    """Return False when the same sender repeats identical text back to back.

    Only consecutive messages are compared: an intervening message resets the
    window so a student can legitimately re-ask a question after another turn.
    """
    if not phone_number:
        return True
    key = _normalise_content(message_text)
    if not key:
        return True
    window = (
        DUPLICATE_TEXT_TTL_SECONDS if window_seconds is None else window_seconds
    )
    if window <= 0:
        return True
    now = time.monotonic()
    with _recent_texts_lock:
        previous = _recent_texts.get(phone_number)
        if previous is not None:
            previous_key, first_at = previous
            if previous_key == key and now - first_at <= window:
                return False
        _recent_texts[phone_number] = (key, now)
        if len(_recent_texts) > 1024:
            stale = [
                phone
                for phone, (_, at) in _recent_texts.items()
                if now - at > window
            ]
            for phone in stale:
                _recent_texts.pop(phone, None)
    return True
