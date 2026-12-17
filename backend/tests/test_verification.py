"""Verified student-ID registration (no database; in-memory fallback)."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services import memory_store, verification


@pytest.fixture(autouse=True)
def _reset_memory_store():
    memory_store.reset()
    yield
    memory_store.reset()


def _student(**overrides):
    values = {
        "id_number": None,
        "full_name": "WhatsApp 23225000000",
        "phone_number": "23225000000",
        "registered_phone": "23225000000",
        "wa_id": None,
        "otp_verified": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _capture_code(monkeypatch):
    sent = {}

    def fake_send(registered, code):
        sent["phone"] = registered
        sent["code"] = code
        return True

    monkeypatch.setattr(verification, "_deliver_code", fake_send)
    return sent


def test_sender_on_the_registered_phone_is_verified_without_a_code():
    student = _student()

    status, reply = verification.start_verification(
        None, student, "23225000000", "905004466"
    )

    assert status == "verified"
    assert reply is None
    assert student.id_number == "905004466"
    assert student.wa_id == "23225000000"
    assert student.otp_verified is True


def test_missing_registered_phone_hands_off_and_reveals_nothing():
    student = _student(registered_phone=None)

    status, reply = verification.start_verification(
        None, student, "23225000000", "905004466"
    )

    assert status == "handoff"
    assert reply == verification.HANDOFF
    assert student.id_number is None
    assert student.otp_verified is False


def test_other_number_gets_a_masked_code_message(monkeypatch):
    sent = _capture_code(monkeypatch)
    student = _student(registered_phone="23225000001")

    status, reply = verification.start_verification(
        None, student, "23225000000", "905004466"
    )

    assert status == "code_sent"
    assert sent["phone"] == "23225000001"
    assert sent["code"].isdigit() and len(sent["code"]) == verification.CODE_LENGTH
    assert "23225000001" not in reply
    assert "6-digit verification code" in reply
    assert student.otp_verified is False


def test_code_verifies_and_binds_once(monkeypatch):
    sent = _capture_code(monkeypatch)
    student = _student(registered_phone="23225000001")
    verification.start_verification(None, student, "23225000000", "905004466")

    status, reply = verification.verify_code(
        None, student, "23225000000", sent["code"]
    )

    assert status == "verified"
    assert reply is None
    assert student.id_number == "905004466"
    assert student.otp_verified is True

    again, _ = verification.verify_code(None, student, "23225000000", sent["code"])
    assert again == "no_code"


def test_wrong_code_is_rejected_then_locks_after_five_attempts(monkeypatch):
    _capture_code(monkeypatch)
    student = _student(registered_phone="23225000001")
    verification.start_verification(None, student, "23225000000", "905004466")

    for _ in range(verification.MAX_ATTEMPTS - 1):
        status, reply = verification.verify_code(
            None, student, "23225000000", "000000"
        )
        assert status == "invalid"
        assert reply == verification.INVALID_CODE

    status, reply = verification.verify_code(None, student, "23225000000", "000000")
    assert status == "locked"
    assert "locked" in reply.lower()
    assert student.otp_verified is False

    status, _ = verification.start_verification(
        None, student, "23225000000", "905004466"
    )
    assert status == "locked"


def test_second_request_within_a_minute_is_cooled_down(monkeypatch):
    _capture_code(monkeypatch)
    student = _student(registered_phone="23225000001")
    verification.start_verification(None, student, "23225000000", "905004466")

    status, reply = verification.start_verification(
        None, student, "23225000000", "905004466"
    )

    assert status == "cooldown"
    assert reply == verification.COOLDOWN


def test_three_sends_in_an_hour_are_rate_limited(monkeypatch):
    _capture_code(monkeypatch)
    now = datetime.now(timezone.utc) - timedelta(seconds=120)
    for _ in range(verification.MAX_SENDS_PER_WINDOW):
        memory_store.add_whatsapp_verification(
            "23225000000",
            "905004466",
            "hash",
            now + timedelta(minutes=10),
            now,
        )
    student = _student(registered_phone="23225000001")

    status, reply = verification.start_verification(
        None, student, "23225000000", "905004466"
    )

    assert status == "rate_limited"
    assert reply == verification.RATE_LIMITED


def test_expired_code_is_not_accepted(monkeypatch):
    _capture_code(monkeypatch)
    student = _student(registered_phone="23225000001")
    now = datetime.now(timezone.utc)
    memory_store.add_whatsapp_verification(
        "23225000000",
        "905004466",
        verification._hash_code("123456"),
        now - timedelta(seconds=1),
        now - timedelta(minutes=11),
    )

    status, reply = verification.verify_code(None, student, "23225000000", "123456")

    assert status == "no_code"
    assert reply == verification.NO_ACTIVE_CODE


def test_verified_number_cannot_be_relinked_silently():
    student = _student(wa_id="23225000009", otp_verified=True)

    status, reply = verification.start_verification(
        None, student, "23225000000", "905004466"
    )

    assert status == "relink"
    assert reply == verification.RELINK
    assert student.wa_id == "23225000009"


def test_wa_id_for_prefers_the_bound_whatsapp_number():
    assert verification.wa_id_for(_student(wa_id="23225000009")) == "23225000009"
    assert verification.wa_id_for(_student(wa_id=None)) == "23225000000"
