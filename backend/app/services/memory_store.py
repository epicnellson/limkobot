"""In-process fallback store for a deployment without ``DATABASE_URL``.

The production path is Postgres (``chat_store``/``student_store``); this module
mirrors the same operations in memory so the API, the webhook and the test
suite still work when no database is configured. State is per process and is
lost on restart, so it must never be treated as durable.
"""

import hmac
import logging
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from app.services import reply_engine, sentiment
from app.services.auth_service import generate_otp

logger = logging.getLogger(__name__)

_lock = threading.Lock()

_students = {}
_conversation_logs = {}
_document_requests = {}
_sentiment_flags = {}
_otps = {}
_otp_requests = {}
_last_intents = {}
_whatsapp_verifications = {}
_verification_locks = {}
_registered_phones = set()

OTP_TTL_SECONDS = 5 * 60
OTP_MAX_ATTEMPTS = 5
OTP_REQUEST_WINDOW_SECONDS = 60
OTP_REQUEST_MAX_PER_WINDOW = 3


class OTPRequestRateLimited(Exception):
    """Raised when a phone asks for verification codes faster than allowed."""


DOC_TYPES = (
    "prospectus",
    "fee_schedule",
    "transcript",
    "student_handbook",
    "academic_calendar",
    "other",
)

RULE_INTENTS = reply_engine.RULE_INTENTS

NEGATIVE_WORDS = reply_engine.NEGATIVE_WORDS

MENU = reply_engine.MENU


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id() -> str:
    return str(uuid.uuid4())


def reset() -> None:
    """Clear the in-memory store (tests)."""
    with _lock:
        _students.clear()
        _conversation_logs.clear()
        _document_requests.clear()
        _sentiment_flags.clear()
        _otps.clear()
        _otp_requests.clear()
        _last_intents.clear()
        _whatsapp_verifications.clear()
        _verification_locks.clear()
        _registered_phones.clear()


def _normalize_phone(phone_number: str) -> str:
    return str(phone_number or "").strip()


def register_phone(phone_number: str) -> None:
    """Add a phone to the fallback allow-list used when no database is configured."""
    phone = _normalize_phone(phone_number)
    if not phone:
        return
    with _lock:
        _registered_phones.add(phone)


def is_registered_phone(phone_number: str) -> bool:
    phone = _normalize_phone(phone_number)
    if not phone:
        return False
    with _lock:
        return phone in _registered_phones


def get_or_create_student(phone_number: str) -> dict:
    with _lock:
        student = _students.get(phone_number)
        if student is None:
            student = {
                "student_id": _new_id(),
                "phone_number": phone_number,
                "full_name": None,
                "programme": None,
                "id_number": None,
                "registered_phone": None,
                "wa_id": None,
                "otp_verified": False,
                "created_at": _now(),
            }
            _students[phone_number] = student
        return student


def get_student_by_id(student_id: str) -> dict | None:
    with _lock:
        for student in _students.values():
            if student["student_id"] == student_id:
                return student
    return None


def _check_otp_request_rate(phone_number: str) -> None:
    """Allow at most OTP_REQUEST_MAX_PER_WINDOW codes per phone per window."""
    now = time.monotonic()
    cutoff = now - OTP_REQUEST_WINDOW_SECONDS
    with _lock:
        recent = [t for t in _otp_requests.get(phone_number, []) if t > cutoff]
        if len(recent) >= OTP_REQUEST_MAX_PER_WINDOW:
            _otp_requests[phone_number] = recent
            raise OTPRequestRateLimited(phone_number)
        recent.append(now)
        _otp_requests[phone_number] = recent


def request_otp(phone_number: str) -> dict:
    """Create/fetch the student and store a fresh 6-digit code (5-min expiry).

    Raises OTPRequestRateLimited when the phone requests codes too quickly.
    Returns {"student": ..., "code": ...} so the router can deliver the code.
    """
    _check_otp_request_rate(phone_number)
    student = get_or_create_student(phone_number)
    now = datetime.now(timezone.utc)
    code = generate_otp()
    with _lock:
        _otps[student["student_id"]] = {
            "code": code,
            "expires_at": (now + timedelta(seconds=OTP_TTL_SECONDS)).isoformat(),
            "used": False,
            "attempts": 0,
            "created_at": now.isoformat(),
        }
    return {"student": student, "code": code}


def verify_otp(phone_number: str, code: str) -> dict | None:
    """Validate an unexpired, unused OTP. On success marks it used and sets
    students.otp_verified=True, returning the student. Returns None otherwise.

    Wrong guesses are counted; the code is burned after OTP_MAX_ATTEMPTS so a
    6-digit code cannot be brute-forced within its lifetime.
    """
    student = _students.get(phone_number)
    if student is None:
        return None
    with _lock:
        otp = _otps.get(student["student_id"])
        if otp is None:
            return None
        expires_at = datetime.fromisoformat(otp["expires_at"])
        if otp["used"] or expires_at < datetime.now(timezone.utc):
            return None
        if not hmac.compare_digest(str(otp["code"]), str(code)):
            otp["attempts"] = otp.get("attempts", 0) + 1
            if otp["attempts"] >= OTP_MAX_ATTEMPTS:
                otp["used"] = True
            return None
        otp["used"] = True
    student["otp_verified"] = True
    return student


def get_active_otp(phone_number: str) -> dict | None:
    """Return a copy of the current OTP row for a phone number (tests)."""
    student = _students.get(phone_number)
    if student is None:
        return None
    with _lock:
        otp = _otps.get(student["student_id"])
        return dict(otp) if otp else None


def invalidate_pending_otps(phone_number: str) -> int:
    """Burn the active in-memory OTP for a phone; returns how many were burned."""
    student = _students.get(phone_number)
    if student is None:
        return 0
    with _lock:
        otp = _otps.get(student["student_id"])
        if otp is None or otp.get("used"):
            return 0
        otp["used"] = True
        return 1


def invalidate_whatsapp_verifications(wa_id: str) -> int:
    """Mark unused in-memory WhatsApp verification codes for ``wa_id`` used."""
    count = 0
    with _lock:
        for row in _whatsapp_verifications.values():
            if row.get("wa_id") == wa_id and not row.get("used"):
                row["used"] = True
                count += 1
    return count


def force_expire_otp(phone_number: str) -> None:
    """Backdate the current OTP's expiry so it reads as expired (tests)."""
    student = _students.get(phone_number)
    if student is None:
        return
    with _lock:
        otp = _otps.get(student["student_id"])
        if otp is not None:
            otp["expires_at"] = (
                datetime.now(timezone.utc) - timedelta(seconds=1)
            ).isoformat()


def whatsapp_verifications() -> list[dict]:
    """All WhatsApp verification rows (live dicts used by verification)."""
    with _lock:
        return list(_whatsapp_verifications.values())


def add_whatsapp_verification(
    wa_id: str, id_number: str, code_hash: str, expires_at, now
) -> dict:
    def _iso(value):
        return value.isoformat() if hasattr(value, "isoformat") else value

    row = {
        "id": _new_id(),
        "wa_id": wa_id,
        "id_number": id_number,
        "code_hash": code_hash,
        "expires_at": _iso(expires_at),
        "attempts": 0,
        "used": False,
        "created_at": _iso(now),
    }
    with _lock:
        _whatsapp_verifications[row["id"]] = row
    return row


def get_verification_lock(scope: str, value: str) -> dict | None:
    with _lock:
        lock = _verification_locks.get((scope, value))
        return dict(lock) if lock else None


def set_verification_lock(scope: str, value: str, until, reason: str) -> None:
    locked_until = until.isoformat() if hasattr(until, "isoformat") else until
    with _lock:
        _verification_locks[(scope, value)] = {
            "scope": scope,
            "lock_value": value,
            "locked_until": locked_until,
            "reason": reason,
        }


def _log_message(
    student_id: str,
    message_text: str,
    intent_type=None,
    sentiment_score=None,
    sender: str = "bot",
) -> dict:
    log = {
        "log_id": _new_id(),
        "student_id": student_id,
        "sender": sender,
        "message_text": message_text,
        "intent_type": intent_type,
        "sentiment_score": sentiment_score,
        "timestamp": _now(),
    }
    with _lock:
        _conversation_logs[log["log_id"]] = log
    return log


HISTORY_MESSAGE_LIMIT = 6
HISTORY_MESSAGE_CHARS = 400
HISTORY_TOTAL_CHARS = 1600
CONTEXT_TTL_MINUTES = 30


def recent_history(
    phone_number: str, limit: int = HISTORY_MESSAGE_LIMIT
) -> str | None:
    """Plain-text transcript of recent in-memory messages, oldest first."""
    student = _students.get(phone_number)
    if student is None:
        return None
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=CONTEXT_TTL_MINUTES)
    with _lock:
        logs = [
            dict(log)
            for log in _conversation_logs.values()
            if log.get("student_id") == student["student_id"]
        ]
    recent = []
    for log in logs:
        try:
            timestamp = datetime.fromisoformat(log.get("timestamp") or "")
        except ValueError:
            continue
        if timestamp >= cutoff:
            recent.append((timestamp, log))
    recent.sort(key=lambda item: item[0])
    lines: list[str] = []
    used = 0
    for _, log in reversed(recent[-max(1, limit):]):
        text = " ".join((log.get("message_text") or "").split())[:HISTORY_MESSAGE_CHARS]
        if not text:
            continue
        speaker = "Student" if log.get("sender") == "user" else "LimkoBot"
        line = f"{speaker}: {text}"
        if lines and used + len(line) + 1 > HISTORY_TOTAL_CHARS:
            break
        lines.append(line)
        used += len(line) + 1
    lines.reverse()
    return "\n".join(lines) or None


def add_flag(log: dict, severity: str) -> dict:
    flag = {
        "flag_id": _new_id(),
        "log_id": log["log_id"],
        "severity": severity,
        "reviewed_by": None,
        "resolved": False,
    }
    with _lock:
        _sentiment_flags[flag["flag_id"]] = flag
    return flag


def ask(phone_number: str, message_text: str) -> dict:
    student = get_or_create_student(phone_number)

    history = recent_history(phone_number)
    user_message = _log_message(
        student["student_id"], message_text, sender="user"
    )
    with _lock:
        last_intent = _last_intents.get(phone_number)
    bot_reply, intent_type, routing = reply_engine.select_reply(
        message_text, last_intent, conversation_history=history
    )

    if intent_type in reply_engine.RAG_FIRST_INTENTS:
        with _lock:
            _last_intents[phone_number] = intent_type
    elif routing == "followup":
        with _lock:
            _last_intents.pop(phone_number, None)

    assessed = sentiment.score_message(message_text)
    flagged = assessed.flagged or reply_engine.is_negative(message_text)
    if flagged and not assessed.flagged:
        assessed_score = reply_engine.NEGATIVE_SCORE
        severity = reply_engine.FLAG_SEVERITY
    else:
        assessed_score = assessed.score
        severity = assessed.severity or reply_engine.FLAG_SEVERITY
    user_message["sentiment_score"] = assessed_score
    if flagged:
        flag = add_flag(user_message, severity)
        logger.info(
            "Created sentiment flag %s on log %s",
            flag["flag_id"],
            user_message["log_id"],
        )

    bot_message = _log_message(
        student["student_id"], bot_reply, intent_type=intent_type
    )

    return {
        "user_message": user_message,
        "bot_message": bot_message,
        "sources": [],
        "routing": routing,
    }


def create_document_request(phone_number: str, doc_type: str) -> dict:
    student = get_or_create_student(phone_number)
    request = {
        "request_id": _new_id(),
        "student_id": student["student_id"],
        "doc_type": doc_type,
        "status": "pending",
        "generated_at": None,
    }
    with _lock:
        _document_requests[request["request_id"]] = request
    return request


def list_document_requests(phone_number: str) -> list[dict]:
    student = get_or_create_student(phone_number)
    with _lock:
        return [
            request
            for request in _document_requests.values()
            if request["student_id"] == student["student_id"]
        ]


def list_flags(resolved: bool | None = None, severity: str | None = None) -> list[dict]:
    flags = list(_sentiment_flags.values())
    if resolved is not None:
        flags = [flag for flag in flags if flag["resolved"] is resolved]
    if severity is not None:
        flags = [flag for flag in flags if flag["severity"] == severity]

    result = []
    for flag in flags:
        log = _conversation_logs.get(flag["log_id"])
        result.append(
            {
                "flag_id": flag["flag_id"],
                "log_id": flag["log_id"],
                "severity": flag["severity"],
                "reviewed_by": flag["reviewed_by"],
                "resolved": flag["resolved"],
                "message_text": log["message_text"] if log else None,
                "timestamp": log["timestamp"] if log else None,
            }
        )
    return result
