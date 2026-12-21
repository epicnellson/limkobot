"""Durable student authentication and document-request storage.

The REST surface (``/auth/otp/*``, ``/chat/ask``, ``/documents/*``) originally
used the in-process ``memory_store`` store. That lost codes on every restart,
issued tokens that 401'd on another worker, and dropped document requests.
These helpers keep the same return shapes but write to Postgres, falling back
to the stub store only when no database is configured or a query fails.
"""

import hashlib
import hmac
import logging
from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.database import SessionLocal
from app.models import DocumentRequest, Student, StudentOtp
from app.services import memory_store
from app.services.auth_service import generate_otp
from app.services.privacy import mask_phone

logger = logging.getLogger(__name__)

OTP_TTL_SECONDS = 5 * 60
OTP_MAX_ATTEMPTS = 5
OTP_REQUEST_WINDOW_SECONDS = 60
OTP_REQUEST_MAX_PER_WINDOW = 3

# Re-export so routers and tests keep catching one exception type.
OTPRequestRateLimited = memory_store.OTPRequestRateLimited


def database_available() -> bool:
    return SessionLocal is not None


def _hash_code(code: str) -> str:
    return hashlib.sha256(str(code).encode("utf-8")).hexdigest()


def _student_dict(student: Student) -> dict:
    return {
        "student_id": str(student.student_id),
        "phone_number": student.phone_number,
        "full_name": student.full_name,
        "programme": student.programme,
        "id_number": student.id_number,
        "otp_verified": bool(student.otp_verified),
        "created_at": (
            student.created_at.isoformat() if student.created_at is not None else None
        ),
    }


def register_phone(phone_number: str) -> bool:
    """Set a student's ``registered_phone`` so the number may request an OTP.

    Returns True when the number is registered in the database (or the memory
    fallback allow-list); returns False when no matching student row exists or
    the student already has a registered phone, logging a masked warning.
    """
    phone = str(phone_number or "").strip()
    if not phone:
        return False
    if not database_available():
        memory_store.register_phone(phone)
        return True
    try:
        with SessionLocal() as db:
            student = (
                db.query(Student)
                .filter(Student.phone_number == phone)
                .one_or_none()
            )
            if student is None:
                logger.warning(
                    "No student row found when registering allow-list phone %s",
                    mask_phone(phone),
                )
                return False
            if student.registered_phone:
                logger.warning(
                    "Student already has a registered phone; not overwriting with %s",
                    mask_phone(phone),
                )
                return False
            student.registered_phone = phone
            db.commit()
            return True
    except Exception:  # noqa: BLE001 - fallback allow-list still works
        logger.exception(
            "Could not register %s in the database; using stub allow-list",
            mask_phone(phone),
        )
        memory_store.register_phone(phone)
        return True


def is_registered_phone(phone_number: str) -> bool:
    """Return True only for numbers already registered with the university."""
    phone = str(phone_number or "").strip()
    if not phone:
        return False
    if not database_available():
        return memory_store.is_registered_phone(phone)
    try:
        with SessionLocal() as db:
            found = (
                db.query(Student.student_id)
                .filter(Student.registered_phone == phone)
                .first()
            )
            return found is not None
    except Exception:  # noqa: BLE001 - never block on an allow-list lookup
        logger.exception(
            "Database registered-phone lookup failed for %s; using stub allow-list",
            mask_phone(phone),
        )
        return memory_store.is_registered_phone(phone)


def _get_or_create_student(db, phone_number: str) -> tuple[Student, bool]:
    student = (
        db.query(Student).filter(Student.phone_number == phone_number).one_or_none()
    )
    if student is not None:
        return student, False

    student = Student(phone_number=phone_number, full_name=f"WhatsApp {phone_number}")
    db.add(student)
    db.flush()
    return student, True


def request_otp(phone_number: str) -> dict:
    """Create and persist a fresh 6-digit code for ``phone_number``."""
    if not database_available():
        return memory_store.request_otp(phone_number)

    try:
        with SessionLocal() as db:
            student, _created = _get_or_create_student(db, phone_number)
            cutoff = datetime.now(timezone.utc) - timedelta(
                seconds=OTP_REQUEST_WINDOW_SECONDS
            )
            recent = (
                db.query(StudentOtp)
                .filter(
                    StudentOtp.student_id == student.student_id,
                    StudentOtp.created_at >= cutoff,
                )
                .count()
            )
            if recent >= OTP_REQUEST_MAX_PER_WINDOW:
                raise OTPRequestRateLimited(phone_number)

            code = generate_otp()
            db.add(
                StudentOtp(
                    student_id=student.student_id,
                    code_hash=_hash_code(code),
                    expires_at=datetime.now(timezone.utc)
                    + timedelta(seconds=OTP_TTL_SECONDS),
                )
            )
            db.commit()
            return {"student": _student_dict(student), "code": code}
    except OTPRequestRateLimited:
        raise
    except Exception:  # noqa: BLE001 - never block a student behind a DB hiccup
        logger.exception(
            "Database OTP request failed for %s; using stub store",
            mask_phone(phone_number),
        )
        return memory_store.request_otp(phone_number)


def invalidate_pending_otps(phone_number: str, db=None) -> int:
    """Burn every unused login OTP for ``phone_number``; returns the count."""
    if db is None and not database_available():
        return memory_store.invalidate_pending_otps(phone_number)

    owned = db is None
    session = SessionLocal() if owned else db
    try:
        student = (
            session.query(Student)
            .filter(Student.phone_number == phone_number)
            .one_or_none()
        )
        if student is None:
            return 0
        burned = (
            session.query(StudentOtp)
            .filter(
                StudentOtp.student_id == student.student_id,
                StudentOtp.used.is_(False),
            )
            .update({StudentOtp.used: True}, synchronize_session=False)
        )
        if owned:
            session.commit()
        return int(burned or 0)
    except Exception:  # noqa: BLE001 - cancelling must not fail on a DB hiccup
        logger.exception(
            "Could not invalidate pending OTPs for %s", mask_phone(phone_number)
        )
        if owned and session is not None:
            session.rollback()
        return memory_store.invalidate_pending_otps(phone_number)
    finally:
        if owned and session is not None:
            session.close()


def verify_otp(phone_number: str, code: str) -> dict | None:
    """Validate the newest unused code, burn it, and mark the student verified."""
    if not database_available():
        return memory_store.verify_otp(phone_number, code)

    try:
        with SessionLocal() as db:
            student = (
                db.query(Student)
                .filter(Student.phone_number == phone_number)
                .one_or_none()
            )
            if student is None:
                return None

            otp = (
                db.query(StudentOtp)
                .filter(StudentOtp.student_id == student.student_id)
                .order_by(StudentOtp.created_at.desc())
                .first()
            )
            if otp is None or otp.used or otp.attempts >= OTP_MAX_ATTEMPTS:
                return None

            now = datetime.now(timezone.utc)
            expires_at = otp.expires_at
            if expires_at is not None and expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at is None or expires_at < now:
                return None

            if not hmac.compare_digest(otp.code_hash, _hash_code(code)):
                otp.attempts += 1
                if otp.attempts >= OTP_MAX_ATTEMPTS:
                    otp.used = True
                db.commit()
                return None

            otp.used = True
            student.otp_verified = True
            db.commit()
            return _student_dict(student)
    except Exception:  # noqa: BLE001 - never block a student behind a DB hiccup
        logger.exception(
            "Database OTP verify failed for %s; using stub store",
            mask_phone(phone_number),
        )
        return memory_store.verify_otp(phone_number, code)


def get_student_by_id(student_id: str) -> dict | None:
    if not database_available():
        return memory_store.get_student_by_id(student_id)

    try:
        key = UUID(str(student_id))
    except (ValueError, TypeError):
        return None

    try:
        with SessionLocal() as db:
            student = db.get(Student, key)
            return _student_dict(student) if student is not None else None
    except Exception:  # noqa: BLE001 - a DB hiccup must not invalidate a token
        logger.exception("Database student lookup failed for %s; using stub store", student_id)
        return memory_store.get_student_by_id(student_id)


def create_document_request(phone_number: str, doc_type: str) -> dict:
    if not database_available():
        return memory_store.create_document_request(phone_number, doc_type)

    try:
        with SessionLocal() as db:
            student, _created = _get_or_create_student(db, phone_number)
            request = DocumentRequest(
                student_id=student.student_id, doc_type=doc_type, status="pending"
            )
            db.add(request)
            db.commit()
            return {
                "request_id": str(request.request_id),
                "student_id": str(student.student_id),
                "doc_type": request.doc_type,
                "status": request.status,
                "generated_at": request.generated_at,
            }
    except Exception:  # noqa: BLE001 - never block a student behind a DB hiccup
        logger.exception(
            "Database document request failed for %s; using stub store",
            mask_phone(phone_number),
        )
        return memory_store.create_document_request(phone_number, doc_type)


def list_document_requests(phone_number: str) -> list[dict]:
    if not database_available():
        return memory_store.list_document_requests(phone_number)

    try:
        with SessionLocal() as db:
            student = (
                db.query(Student)
                .filter(Student.phone_number == phone_number)
                .one_or_none()
            )
            if student is None:
                return []
            requests = (
                db.query(DocumentRequest)
                .filter(DocumentRequest.student_id == student.student_id)
                .order_by(DocumentRequest.created_at.desc())
                .all()
            )
            return [
                {
                    "request_id": str(request.request_id),
                    "student_id": str(request.student_id),
                    "doc_type": request.doc_type,
                    "status": request.status,
                    "generated_at": request.generated_at,
                }
                for request in requests
            ]
    except Exception:  # noqa: BLE001 - never block a student behind a DB hiccup
        logger.exception(
            "Database document request list failed for %s; using stub store",
            mask_phone(phone_number),
        )
        return memory_store.list_document_requests(phone_number)
