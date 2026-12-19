"""Finance record replies (Part B1).

Students can only see their own record: either their WhatsApp number matches
the registered phone on file, or their student ID is OTP-verified. Anything
else starts verification first. Balances are never written to logs.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

logger = logging.getLogger(__name__)

VERIFY_PROMPT = (
    "To check your finance record I first need to confirm your student ID. "
    "Please send your student ID number (for example 905004466)."
)
NO_RECORD_TEXT = (
    "I couldn't find a finance record for your account yet. Reply SUPPORT to "
    "talk to the Finance Office."
)
UNAVAILABLE_TEXT = (
    "I can't check your finance record right now. Please try again shortly, or "
    "reply SUPPORT to talk to the Finance Office."
)
PAYMENT_HINT = (
    "How to pay: pay at the Finance Office or the bank branch on your invoice, "
    "then have your deposit slip verified by Finance. Reply SUPPORT to talk to "
    "the Finance Office."
)


def _session():
    try:
        from app.database import SessionLocal
    except Exception:  # noqa: BLE001 - optional feature
        return None
    return SessionLocal() if SessionLocal is not None else None


def _digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _same_phone(left, right) -> bool:
    a, b = _digits(left), _digits(right)
    if not a or not b:
        return False
    if a == b:
        return True
    shorter = min(len(a), len(b))
    return shorter >= 9 and a[-shorter:] == b[-shorter:]


def _registered_phone_matches(student) -> bool:
    return _same_phone(
        getattr(student, "registered_phone", None),
        getattr(student, "phone_number", None),
    ) or _same_phone(
        getattr(student, "registered_phone", None),
        getattr(student, "wa_id", None),
    )


def can_view(student) -> bool:
    """True when this sender may see their own finance record."""
    if student is None:
        return False
    if _registered_phone_matches(student):
        return True
    return bool(
        getattr(student, "otp_verified", False) is True
        and (getattr(student, "id_number", None) or "").strip()
    )


def _lookup(db, student):
    from app.models.finance_record import FinanceRecord

    query = db.query(FinanceRecord).filter(FinanceRecord.enabled.is_(True))
    id_number = (getattr(student, "id_number", None) or "").strip()
    if id_number and getattr(student, "otp_verified", False) is True:
        record = query.filter(FinanceRecord.student_id_number == id_number).first()
        if record is not None:
            return record
    if _registered_phone_matches(student):
        candidates = {
            str(value).strip()
            for value in (
                getattr(student, "registered_phone", None),
                getattr(student, "phone_number", None),
                getattr(student, "wa_id", None),
            )
            if value
        }
        digits = {_digits(value) for value in candidates}
        for value in list(candidates) + sorted(digits):
            record = (
                query.filter(FinanceRecord.registered_phone == value).first()
            )
            if record is not None:
                return record
    return None


def format_amount(value, currency: str = "NLE") -> str:
    try:
        amount = Decimal(str(value if value is not None else 0))
    except (InvalidOperation, ValueError, TypeError):
        amount = Decimal("0")
    code = (currency or "NLE").strip() or "NLE"
    return f"{code} {amount:,.2f}"


def outstanding_amount(record) -> Decimal:
    try:
        due = Decimal(str(getattr(record, "amount_due", 0) or 0))
        paid = Decimal(str(getattr(record, "amount_paid", 0) or 0))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0")
    balance = due - paid
    return balance if balance > 0 else Decimal("0")


def _format_date(value) -> str:
    if value is None:
        return "No payment recorded"
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return value.strftime("%d %b %Y")
    return str(value)


def format_record(record) -> str:
    name = (getattr(record, "full_name", None) or "").strip()
    currency = getattr(record, "currency", None) or "NLE"
    lines = [f"*Finance — {name or 'your account'}*"]
    if getattr(record, "student_id_number", None):
        lines.append(f"Student ID: {record.student_id_number}")
    programme = (getattr(record, "programme", None) or "").strip()
    if programme:
        lines.append(f"Programme: {programme}")
    level = (getattr(record, "level", None) or "").strip()
    semester = (getattr(record, "semester", None) or "").strip()
    if level or semester:
        lines.append(" • ".join(part for part in (level, semester) if part))
    lines.append("")
    lines.append(f"Amount due: {format_amount(getattr(record, 'amount_due', 0), currency)}")
    lines.append(
        f"Amount paid: {format_amount(getattr(record, 'amount_paid', 0), currency)}"
    )
    lines.append(
        f"Outstanding balance: "
        f"{format_amount(outstanding_amount(record), currency)}"
    )
    lines.append(
        f"Last payment: {_format_date(getattr(record, 'last_payment_date', None))}"
    )
    lines.append("")
    lines.append(PAYMENT_HINT)
    return "\n".join(lines)


def _require_access(db, student) -> str | None:
    if can_view(student):
        return None
    id_number = (getattr(student, "id_number", None) or "").strip()
    if id_number:
        from app.services import verification

        status, prompt = verification.start_verification(
            db, student, verification.wa_id_for(student), id_number
        )
        if status == "verified":
            return None
        return prompt or verification.HANDOFF
    try:
        from app.services import onboarding

        student.pending_intent = "finance"
        student.onboarding_state = onboarding.ID_ONLY
    except Exception:  # noqa: BLE001 - still ask for the ID
        pass
    return VERIFY_PROMPT


def menu_reply(student=None, db=None) -> str:
    """Reply for the Finance menu entry (own record after verification)."""
    if student is None:
        return VERIFY_PROMPT
    own = db is None
    if own:
        db = _session()
        if db is None:
            return UNAVAILABLE_TEXT
    try:
        blocked = _require_access(db, student)
        if blocked:
            return blocked
        record = _lookup(db, student)
    except Exception:  # noqa: BLE001 - table may not exist yet
        if own:
            db.rollback()
        return UNAVAILABLE_TEXT
    finally:
        if own and db is not None:
            db.close()
    if record is None:
        return NO_RECORD_TEXT + "\n\n" + PAYMENT_HINT
    return format_record(record)


def resume_reply(db, student=None):
    """After ID verification completes, answer the pending finance request."""
    if student is None or db is None:
        return None
    try:
        record = _lookup(db, student)
    except Exception:  # noqa: BLE001 - table may not exist yet
        return None
    student.pending_intent = None
    if record is None:
        return NO_RECORD_TEXT + "\n\n" + PAYMENT_HINT, "finance", "menu"
    return format_record(record), "finance", "menu"
