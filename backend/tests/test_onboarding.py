from types import SimpleNamespace

import pytest

from app.services import memory_store, onboarding


@pytest.fixture(autouse=True)
def _reset_memory_store():
    memory_store.reset()
    yield
    memory_store.reset()


def _student(**overrides):
    values = {
        "onboarding_state": None,
        "full_name": "WhatsApp 23225000000",
        "id_number": None,
        "programme": None,
        "phone_number": "23225000000",
        "registered_phone": "23225000000",
        "wa_id": None,
        "otp_verified": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_parse_identity_extracts_name_and_nine_digit_id():
    name, student_id = onboarding.parse_identity("John Bangura 905004466")
    assert name == "John Bangura"
    assert student_id == "905004466"


def test_parse_identity_handles_labels_and_reversed_order():
    name, student_id = onboarding.parse_identity("905004466 - Mary Rashidatu Maiteh Mahoi")
    assert name == "Mary Rashidatu Maiteh Mahoi"
    assert student_id == "905004466"

    name, student_id = onboarding.parse_identity("My name is John Bangura and my ID is 905004466")
    assert name == "John Bangura"
    assert student_id == "905004466"


def test_parse_identity_ignores_greeting_without_id():
    name, student_id = onboarding.parse_identity("Hi there")
    assert student_id is None
    assert isinstance(name, str)


def test_first_message_does_not_block_on_name_and_id():
    student = _student()

    assert onboarding.step(student, "Hi") is None
    assert student.onboarding_state in (None, onboarding.NEW)

    assert onboarding.step(student, "Hi again") is None
    assert student.onboarding_state in (None, onboarding.NEW)


def test_identity_in_first_message_completes_onboarding():
    student = _student()

    reply, _, _ = onboarding.step(student, "John Bangura 905004466")

    assert student.onboarding_state == onboarding.COMPLETE
    assert student.full_name == "John Bangura"
    assert student.id_number == "905004466"
    assert "John Bangura" in reply

    assert onboarding.step(student, "Thanks") is None


def test_id_alone_completes_without_asking_for_a_name():
    student = _student(onboarding_state=onboarding.AWAITING_IDENTITY)

    reply, _, _ = onboarding.step(student, "905004466")
    assert student.id_number == "905004466"
    assert student.onboarding_state == onboarding.COMPLETE
    assert "905004466" in reply
    assert "full name" not in reply


def test_bare_id_from_a_new_student_is_saved():
    student = _student()

    reply, _, _ = onboarding.step(student, "905004466")

    assert student.id_number == "905004466"
    assert student.onboarding_state == onboarding.COMPLETE
    assert "905004466" in reply


def test_id_inside_a_question_is_not_mistaken_for_identity():
    student = _student()

    assert onboarding.step(student, "call 23279301395 please") is None
    assert student.id_number is None


def test_skip_marks_onboarding_skipped_and_stops_prompting():
    student = _student(onboarding_state=onboarding.AWAITING_IDENTITY)

    reply, _, _ = onboarding.step(student, "SKIP")

    assert student.onboarding_state == onboarding.SKIPPED
    assert "No problem" in reply
    assert onboarding.step(student, "fees") is None


def test_id_only_state_saves_a_later_id_without_asking_for_name():
    student = _student(onboarding_state=onboarding.ID_ONLY)

    reply, _, _ = onboarding.step(student, "905004466")

    assert student.id_number == "905004466"
    assert student.onboarding_state == onboarding.COMPLETE
    assert "905004466" in reply


def test_id_only_state_reasks_when_the_reply_has_no_id():
    student = _student(onboarding_state=onboarding.ID_ONLY)

    reply, _, _ = onboarding.step(student, "not sure")

    assert student.onboarding_state == onboarding.ID_ONLY
    assert reply == onboarding.NEED_ID


def test_name_without_id_is_saved_without_blocking():
    student = _student(onboarding_state=onboarding.AWAITING_IDENTITY)

    reply, _, _ = onboarding.step(student, "John Bangura")

    assert student.full_name == "John Bangura"
    assert student.onboarding_state == onboarding.COMPLETE
    assert "Thanks, John" in reply
    assert "student ID" in reply


def test_awaiting_name_does_not_save_a_question_as_a_name():
    student = _student(onboarding_state=onboarding.AWAITING_NAME)

    reply, _, _ = onboarding.step(student, "What class am I in")

    assert student.full_name == "WhatsApp 23225000000"
    assert student.onboarding_state == onboarding.AWAITING_NAME
    assert "full name" in reply


def test_id_from_another_number_needs_a_code(monkeypatch):
    from app.services import verification

    sent = {}

    def fake_send(registered, code):
        sent["phone"] = registered
        sent["code"] = code
        return True

    monkeypatch.setattr(verification, "_deliver_code", fake_send)
    student = _student(
        registered_phone="23225000001", onboarding_state=onboarding.ID_ONLY
    )

    reply, _, _ = onboarding.step(student, "905004466")

    assert student.id_number is None
    assert student.otp_verified is False
    assert "6-digit verification code" in reply
    assert "23225000001" not in reply
    assert sent["phone"] == "23225000001"

    reply, _, _ = onboarding.step(student, "000000")

    assert student.otp_verified is False
    assert "not correct" in reply

    reply, _, _ = onboarding.step(student, sent["code"])

    assert student.id_number == "905004466"
    assert student.otp_verified is True
    assert "verified your student ID 905004466" in reply


def test_parse_identity_strips_trailing_punctuation():
    _, student_id = onboarding.parse_identity("90500)))))")
    assert student_id == "90500"


# --- Regression: messy IDs, corrections and pass-through ---


def test_messy_id_with_trailing_punctuation_is_saved():
    student = _student()

    reply, _, _ = onboarding.step(student, "90500)))))")

    assert student.id_number == "90500"
    assert student.onboarding_state == onboarding.COMPLETE
    assert "90500" in reply


def test_id_only_question_passes_through_instead_of_being_swallowed():
    student = _student(onboarding_state=onboarding.ID_ONLY)

    assert onboarding.step(student, "What class am I in?") is None
    assert student.onboarding_state == onboarding.ID_ONLY


def test_complete_student_can_correct_the_saved_id():
    student = _student(
        onboarding_state=onboarding.COMPLETE,
        id_number="905004466",
        full_name="John Bangura",
    )

    reply, _, _ = onboarding.step(student, "my student id is 905004467")

    assert student.id_number == "905004467"
    assert "905004467" in reply


def test_complete_student_phone_number_is_not_saved_as_id():
    student = _student(
        onboarding_state=onboarding.COMPLETE,
        id_number="905004466",
        full_name="John Bangura",
    )

    assert onboarding.step(student, "call me on 076123456") is None
    assert student.id_number == "905004466"


def test_complete_student_same_id_gets_a_polite_reminder():
    student = _student(
        onboarding_state=onboarding.COMPLETE,
        id_number="905004466",
        full_name="John Bangura",
    )

    reply, intent, _ = onboarding.step(student, "905004466")

    assert "already saved" in reply.lower()
    assert "didn't catch" not in reply.lower()
    assert intent == "onboarding"
