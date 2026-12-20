"""Verified student-ID registration for WhatsApp.

A WhatsApp sender is linked to the student ID they claim only after proving
control of the phone number registered for that student on file
(``students.registered_phone``). The proof is either:

* the sender's WhatsApp number already equals the registered phone, or
* a single-use 6-digit code sent to the registered phone is echoed back.

Codes are stored as SHA-256 hashes, expire quickly, burn after a few wrong
guesses and are rate limited per sender and per student ID. Failures never
say whether a student ID exists; anything the bot cannot verify is handed to
staff through a support ticket, and re-linking an already bound number is only
done by staff.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.models import Student, User, VerificationLock, WhatsAppVerification
from app.services import lookup_cache, memory_store, state_store, whatsapp_service
from app.services.auth_service import generate_otp
from app.services.privacy import mask_phone

logger = logging.getLogger(__name__)

CODE_LENGTH = 6
CODE_TTL_SECONDS = 10 * 60
CODE_TTL_MINUTES = CODE_TTL_SECONDS // 60
MAX_ATTEMPTS = 5
LOCK_SECONDS = 15 * 60
LOCK_MINUTES = LOCK_SECONDS // 60
RESEND_COOLDOWN_SECONDS = 60
SEND_WINDOW_SECONDS = 60 * 60
MAX_SENDS_PER_WINDOW = 3

CODE_SENT = (
    "I sent a 6-digit verification code to the phone number registered for "
    "student ID {student_id} ({phone}). Reply with that code to finish "
    "verification."
)
INVALID_CODE = "That code is not correct. Please check the 6-digit code and try again."
LOCKED = (
    "Too many incorrect codes. Verification is locked for {minutes} minutes. "
    "Please try again later or ask a staff member for help."
)
RATE_LIMITED = (
    "I have sent several verification codes already. Please wait a while "
    "before requesting another one."
)
COOLDOWN = (
    "I sent a code recently. Please wait a minute before requesting another one."
)
NO_ACTIVE_CODE = (
    "That code is no longer valid. Send your student ID again to get a new code."
)
HANDOFF = (
    "I could not verify that student ID automatically. I have passed your "
    "request to a staff member who will help you shortly."
)
RELINK = (
    "This student ID is already linked to another WhatsApp number. I have "
    "passed your request to a staff member who can help you change it."
)

_CODE_TEXT = (
    "Your LimkoBot verification code is {code}. It expires in {minutes} minutes. "
    "If you did not ask for this, ignore this message."
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _hash_code(code: str) -> str:
    return hashlib.sha256(str(code).encode("utf-8")).hexdigest()


def _digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _get(obj, field, default=None):
    if isinstance(obj, dict):
        return obj.get(field, default)
    return getattr(obj, field, default)


def _set(obj, field, value) -> None:
    if isinstance(obj, dict):
        obj[field] = value
    else:
        setattr(obj, field, value)


def wa_id_for(student) -> str:
    """The sender's WhatsApp number for the student row (digits as received)."""
    value = _get(student, "wa_id") or _get(student, "phone_number") or ""
    return str(value).strip()


def _use_db(db) -> bool:
    return db is not None and hasattr(db, "add") and hasattr(db, "query")


def _verification_rows(db, wa_id: str | None = None, id_number: str | None = None):
    if _use_db(db):
        try:
            query = db.query(WhatsAppVerification)
            if wa_id is not None:
                query = query.filter(WhatsAppVerification.wa_id == wa_id)
            if id_number is not None:
                query = query.filter(WhatsAppVerification.id_number == id_number)
            return list(query.all())
        except Exception:  # noqa: BLE001 - fall back to the in-memory store
            logger.exception("Verification lookup failed; using in-memory store")
    rows = memory_store.whatsapp_verifications()
    if wa_id is not None:
        rows = [row for row in rows if row.get("wa_id") == wa_id]
    if id_number is not None:
        rows = [row for row in rows if row.get("id_number") == id_number]
    return rows


def invalidate_pending(db, wa_id: str | None = None) -> int:
    """Burn every unused verification code for ``wa_id``; returns the count."""
    wa = str(wa_id or "").strip()
    if not wa:
        return 0
    burned = 0
    for row in _verification_rows(db, wa_id=wa):
        if not _get(row, "used", False):
            _set(row, "used", True)
            burned += 1
    return burned


def _add_verification(db, wa_id: str, id_number: str, code_hash: str, now: datetime):
    expires_at = now + timedelta(seconds=CODE_TTL_SECONDS)
    if _use_db(db):
        try:
            row = WhatsAppVerification(
                wa_id=wa_id,
                id_number=id_number,
                code_hash=code_hash,
                expires_at=expires_at,
                created_at=now,
            )
            db.add(row)
            return row
        except Exception:  # noqa: BLE001 - fall back to the in-memory store
            logger.exception("Could not persist verification code; using memory")
    return memory_store.add_whatsapp_verification(
        wa_id, id_number, code_hash, expires_at, now
    )


def _lock_until(db, scope: str, value: str) -> datetime | None:
    if not value:
        return None
    if _use_db(db):
        try:
            lock = (
                db.query(VerificationLock)
                .filter(
                    VerificationLock.scope == scope,
                    VerificationLock.lock_value == value,
                )
                .one_or_none()
            )
        except Exception:  # noqa: BLE001 - fall back to the in-memory store
            logger.exception("Verification lock lookup failed; using memory")
        else:
            if lock is None:
                return None
            until = _as_utc(lock.locked_until)
            return until if until is not None and until > _utcnow() else None
    lock = memory_store.get_verification_lock(scope, value)
    if lock is None:
        return None
    until = _as_utc(lock.get("locked_until"))
    return until if until is not None and until > _utcnow() else None


def _set_lock(db, scope: str, value: str, until: datetime, reason: str) -> None:
    if not value:
        return
    if _use_db(db):
        try:
            lock = (
                db.query(VerificationLock)
                .filter(
                    VerificationLock.scope == scope,
                    VerificationLock.lock_value == value,
                )
                .one_or_none()
            )
            if lock is None:
                db.add(
                    VerificationLock(
                        scope=scope,
                        lock_value=value,
                        locked_until=until,
                        reason=reason,
                    )
                )
            else:
                lock.locked_until = until
                lock.reason = reason
            return
        except Exception:  # noqa: BLE001 - fall back to the in-memory store
            logger.exception("Verification lock update failed; using memory")
    memory_store.set_verification_lock(scope, value, until, reason)


def _active_lock(db, wa_id: str, id_number: str) -> datetime | None:
    return _lock_until(db, "wa", wa_id) or _lock_until(db, "id", id_number)


def _latest(rows):
    if not rows:
        return None

    def _key(row):
        created = _as_utc(_get(row, "created_at")) or datetime.min.replace(
            tzinfo=timezone.utc
        )
        return (created, str(_get(row, "id") or ""))

    return max(rows, key=_key)


def _within(row, now: datetime, seconds: int) -> bool:
    created = _as_utc(_get(row, "created_at"))
    if created is None:
        return False
    return (now - created).total_seconds() < seconds


def _roster_row(db, id_number: str, exclude=None):
    """The imported registrar row carrying ``registered_phone`` for an ID."""
    if not _use_db(db):
        return None
    use_cache = lookup_cache.is_real_session(db)
    snapshots = lookup_cache.get_roster(id_number) if use_cache else None
    if snapshots is None:
        try:
            rows = db.query(Student).filter(Student.id_number == id_number).all()
        except Exception:  # noqa: BLE001 - never block the reply on a lookup
            return None
        snapshots = [
            lookup_cache.roster_snapshot(row)
            for row in rows
            if str(getattr(row, "registered_phone", "") or "").strip()
        ]
        if use_cache:
            lookup_cache.set_roster(id_number, snapshots)
    exclude_id = ""
    if exclude is not None:
        exclude_id = str(getattr(exclude, "student_id", "") or "")
    for snapshot in snapshots:
        if exclude_id and snapshot.get("student_id") == exclude_id:
            continue
        return lookup_cache.roster_from_snapshot(snapshot)
    return None


def _adopt_roster(db, student, id_number: str) -> None:
    roster = _roster_row(db, id_number, exclude=student)
    if roster is None:
        return
    if not str(_get(student, "registered_phone") or "").strip():
        registered = str(getattr(roster, "registered_phone", "") or "").strip()
        if registered:
            _set(student, "registered_phone", registered)
    roster_name = str(getattr(roster, "full_name", "") or "").strip()
    current_name = str(_get(student, "full_name") or "").strip()
    if roster_name and (not current_name or current_name.startswith("WhatsApp ")):
        _set(student, "full_name", roster_name)
    for field in ("programme", "semester"):
        if not str(_get(student, field) or "").strip():
            value = str(getattr(roster, field, "") or "").strip()
            if value:
                _set(student, field, value)


def _bind(db, student, wa_id: str, id_number: str) -> None:
    _set(student, "id_number", id_number)
    _set(student, "wa_id", wa_id)
    _set(student, "otp_verified", True)
    _adopt_roster(db, student, id_number)
    phone = str(_get(student, "phone_number") or "").strip()
    if not phone or not _use_db(db):
        return
    try:
        user = db.query(User).filter(User.phone == phone).one_or_none()
    except Exception:  # noqa: BLE001 - verification must not break the reply
        return
    if user is not None and not getattr(user, "is_verified", False):
        user.is_verified = True


def _bound_elsewhere(db, student, wa_id: str) -> bool:
    if not _use_db(db):
        return False
    try:
        rows = db.query(Student).filter(Student.wa_id == wa_id).all()
    except Exception:  # noqa: BLE001 - never block the reply on a lookup
        return False
    phone = str(_get(student, "phone_number") or "").strip()
    for row in rows:
        if row is student:
            continue
        if str(getattr(row, "phone_number", "") or "").strip() == phone:
            continue
        if str(getattr(row, "wa_id", "") or "").strip() == wa_id:
            return True
    return False


def _handoff(db, wa_id: str, id_number: str) -> None:
    try:
        from app.services import support_service

        support_service.open_support_ticket(
            wa_id, f"WhatsApp verification help (claimed student ID {id_number})"
        )
    except Exception:  # noqa: BLE001 - the student still gets a reply
        logger.exception("Could not open verification handoff ticket")
    try:
        state_store.transition(
            wa_id, state_store.HUMAN_HANDOFF, db=db, last_intent="verification"
        )
    except Exception:  # noqa: BLE001 - state must never break the reply
        logger.exception("Could not record verification handoff state")


def _deliver_code(registered: str, code: str) -> bool:
    text = _CODE_TEXT.format(code=code, minutes=CODE_TTL_MINUTES)
    try:
        sent = whatsapp_service.send_message(registered, text)
    except Exception:  # noqa: BLE001 - surface failure as a handoff
        logger.exception("Failed to send verification code to %s", mask_phone(registered))
        return False
    return sent is not None


def _record_state(wa_id: str, state: str, db) -> None:
    """Keep the durable conversation state in step with verification."""
    try:
        state_store.transition(
            wa_id, state, db=db, last_intent="verification"
        )
    except Exception:  # noqa: BLE001 - state must never break verification
        logger.exception("Could not record verification state")


def start_verification(db, student, wa_id: str, id_number: str) -> tuple[str, str | None]:
    """Begin verifying a claimed student ID for the sender's WhatsApp number.

    Returns ``(status, reply)`` where status is one of ``verified``,
    ``code_sent``, ``handoff``, ``relink``, ``locked``, ``rate_limited`` or
    ``cooldown``. ``verified`` carries no reply because the caller builds the
    confirmation after resolving the student profile.
    """
    wa = str(wa_id or "").strip()
    claimed = str(id_number or "").strip()
    if not wa or not claimed:
        return "handoff", HANDOFF

    registered = str(_get(student, "registered_phone") or "").strip()
    if not registered:
        roster = _roster_row(db, claimed, exclude=student)
        if roster is not None:
            registered = str(getattr(roster, "registered_phone", "") or "").strip()
    if not registered:
        _handoff(db, wa, claimed)
        return "handoff", HANDOFF

    current_wa = _digits(_get(student, "wa_id"))
    if _get(student, "otp_verified") and current_wa and current_wa != _digits(wa):
        _handoff(db, wa, claimed)
        return "relink", RELINK
    if _bound_elsewhere(db, student, wa):
        _handoff(db, wa, claimed)
        return "relink", RELINK

    if _digits(registered) == _digits(wa):
        _bind(db, student, wa, claimed)
        _record_state(wa, state_store.IN_FLOW, db)
        return "verified", None

    now = _utcnow()
    if _active_lock(db, wa, claimed) is not None:
        return "locked", LOCKED.format(minutes=LOCK_MINUTES)

    wa_rows = _verification_rows(db, wa_id=wa)
    id_rows = _verification_rows(db, id_number=claimed)
    if sum(1 for row in wa_rows if _within(row, now, SEND_WINDOW_SECONDS)) >= MAX_SENDS_PER_WINDOW:
        return "rate_limited", RATE_LIMITED
    if sum(1 for row in id_rows if _within(row, now, SEND_WINDOW_SECONDS)) >= MAX_SENDS_PER_WINDOW:
        return "rate_limited", RATE_LIMITED

    for row in (_latest(wa_rows), _latest(id_rows)):
        if row is not None and _within(row, now, RESEND_COOLDOWN_SECONDS):
            return "cooldown", COOLDOWN

    for row in wa_rows:
        if not _get(row, "used", False):
            _set(row, "used", True)

    code = generate_otp(CODE_LENGTH)
    row = _add_verification(db, wa, claimed, _hash_code(code), now)
    if not _deliver_code(registered, code):
        _set(row, "used", True)
        _handoff(db, wa, claimed)
        return "handoff", HANDOFF
    _record_state(wa, state_store.AWAITING_VERIFICATION, db)
    return "code_sent", CODE_SENT.format(
        student_id=claimed, phone=mask_phone(registered)
    )


def verify_code(db, student, wa_id: str, code: str) -> tuple[str, str | None]:
    """Check a code sent to the registered phone and bind on success.

    Returns ``(status, reply)`` where status is one of ``verified``,
    ``invalid``, ``locked`` or ``no_code``.
    """
    wa = str(wa_id or "").strip()
    digits = str(code or "").strip()
    if not wa or not re.fullmatch(rf"\d{{{CODE_LENGTH}}}", digits):
        return "invalid", INVALID_CODE

    now = _utcnow()
    rows = [row for row in _verification_rows(db, wa_id=wa) if not _get(row, "used", False)]
    if not rows:
        if _active_lock(db, wa, "") is not None:
            return "locked", LOCKED.format(minutes=LOCK_MINUTES)
        return "no_code", NO_ACTIVE_CODE

    row = _latest(rows)
    claimed_id = str(_get(row, "id_number") or "").strip()
    if _active_lock(db, wa, claimed_id) is not None:
        return "locked", LOCKED.format(minutes=LOCK_MINUTES)

    expires_at = _as_utc(_get(row, "expires_at"))
    if expires_at is None or expires_at <= now:
        return "no_code", NO_ACTIVE_CODE

    stored = str(_get(row, "code_hash") or "")
    if not stored or not hmac.compare_digest(stored, _hash_code(digits)):
        attempts = int(_get(row, "attempts") or 0) + 1
        _set(row, "attempts", attempts)
        if attempts >= MAX_ATTEMPTS:
            _set(row, "used", True)
            until = now + timedelta(seconds=LOCK_SECONDS)
            _set_lock(db, "wa", wa, until, "too_many_attempts")
            if claimed_id:
                _set_lock(db, "id", claimed_id, until, "too_many_attempts")
            _record_state(wa, state_store.AWAITING_VERIFICATION, db)
            return "locked", LOCKED.format(minutes=LOCK_MINUTES)
        _record_state(wa, state_store.AWAITING_VERIFICATION, db)
        return "invalid", INVALID_CODE

    _set(row, "used", True)
    if not claimed_id:
        return "no_code", NO_ACTIVE_CODE
    _bind(db, student, wa, claimed_id)
    _record_state(wa, state_store.IN_FLOW, db)
    return "verified", None


def new_memory_row_id() -> str:
    return str(uuid4())
