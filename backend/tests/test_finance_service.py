from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.services import finance_service, onboarding, verification


class FakeQuery:
    def __init__(self, record):
        self.record = record

    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return self.record


class FakeDB:
    def __init__(self, record=None):
        self.record = record

    def query(self, *args, **kwargs):
        return FakeQuery(self.record)


def _student(**overrides):
    values = {
        "registered_phone": None,
        "phone_number": "232760000000",
        "wa_id": "232760000000",
        "otp_verified": False,
        "id_number": None,
        "pending_intent": None,
        "onboarding_state": onboarding.COMPLETE,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _record(**overrides):
    values = {
        "full_name": "Test Student",
        "student_id_number": "905004466",
        "programme": "BSc IT",
        "level": "Year 2",
        "semester": "Semester 1",
        "amount_due": Decimal("12000"),
        "amount_paid": Decimal("4500.5"),
        "currency": "NLE",
        "last_payment_date": date(2026, 1, 15),
        "enabled": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_format_amount_uses_nle_and_thousands():
    assert finance_service.format_amount("1234.5") == "NLE 1,234.50"
    assert finance_service.format_amount(None) == "NLE 0.00"
    assert finance_service.format_amount("bad") == "NLE 0.00"


def test_outstanding_amount_never_negative():
    assert finance_service.outstanding_amount(_record()) == Decimal("7499.50")
    assert finance_service.outstanding_amount(
        _record(amount_due=10, amount_paid=20)
    ) == Decimal("0")


def test_can_view_requires_registered_phone_or_verified_id():
    assert finance_service.can_view(_student(registered_phone="232760000000"))
    assert finance_service.can_view(
        _student(otp_verified=True, id_number="905004466")
    )
    assert not finance_service.can_view(
        _student(registered_phone="232799999999")
    )
    assert not finance_service.can_view(_student(otp_verified=True))
    assert not finance_service.can_view(None)


def test_menu_reply_without_student_asks_for_id():
    assert finance_service.menu_reply() == finance_service.VERIFY_PROMPT


def test_unverified_student_without_id_starts_id_onboarding():
    student = _student(registered_phone="232799999999")

    reply = finance_service.menu_reply(student, db=FakeDB())

    assert reply == finance_service.VERIFY_PROMPT
    assert student.pending_intent == "finance"
    assert student.onboarding_state == onboarding.ID_ONLY


def test_unverified_student_with_id_starts_verification(monkeypatch):
    calls = []

    def fake_start(db, student, wa_id, id_number):
        calls.append((wa_id, id_number))
        return "pending", "Enter the OTP we sent you."

    monkeypatch.setattr(verification, "start_verification", fake_start)
    student = _student(
        registered_phone="232799999999", id_number="905004466"
    )

    reply = finance_service.menu_reply(student, db=FakeDB())

    assert reply == "Enter the OTP we sent you."
    assert calls == [("232760000000", "905004466")]


def test_verified_student_sees_own_record(monkeypatch):
    student = _student(registered_phone="232760000000")
    record = _record()
    db = FakeDB(record)

    reply = finance_service.menu_reply(student, db=db)

    assert "Test Student" in reply
    assert "Amount due: NLE 12,000.00" in reply
    assert "Amount paid: NLE 4,500.50" in reply
    assert "Outstanding balance: NLE 7,499.50" in reply
    assert "Last payment: 15 Jan 2026" in reply
    assert finance_service.PAYMENT_HINT in reply


def test_verified_student_without_record_is_told_so():
    student = _student(registered_phone="232760000000")

    reply = finance_service.menu_reply(student, db=FakeDB(None))

    assert finance_service.NO_RECORD_TEXT in reply


def test_own_session_missing_reports_unavailable(monkeypatch):
    monkeypatch.setattr(finance_service, "_session", lambda: None)

    assert finance_service.menu_reply(_student()) == finance_service.UNAVAILABLE_TEXT


def test_lookup_prefers_verified_student_id():
    record = _record()
    db = FakeDB(record)
    student = _student(otp_verified=True, id_number="905004466")

    assert finance_service._lookup(db, student) is record


def test_resume_reply_clears_pending_intent():
    record = _record()
    student = _student(
        registered_phone="232760000000", pending_intent="finance"
    )

    reply, intent, routing = finance_service.resume_reply(FakeDB(record), student)

    assert (intent, routing) == ("finance", "menu")
    assert "Test Student" in reply
    assert student.pending_intent is None
