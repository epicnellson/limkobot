from types import SimpleNamespace

from app.services import onboarding


def _student(**overrides):
    values = {
        "onboarding_state": None,
        "full_name": "WhatsApp 23225000000",
        "id_number": None,
        "programme": None,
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


def test_first_message_asks_for_name_and_id_once():
    student = _student()

    reply, intent, routing = onboarding.step(student, "Hi")

    assert intent == "onboarding"
    assert routing == "onboarding"
    assert "student ID" in reply
    assert student.onboarding_state == onboarding.AWAITING_IDENTITY

    second, _, _ = onboarding.step(student, "Hi again")
    assert "student ID" in second
    assert "Welcome" not in second


def test_identity_in_first_message_completes_onboarding():
    student = _student()

    reply, _, _ = onboarding.step(student, "John Bangura 905004466")

    assert student.onboarding_state == onboarding.COMPLETE
    assert student.full_name == "John Bangura"
    assert student.id_number == "905004466"
    assert "John Bangura" in reply

    assert onboarding.step(student, "Thanks") is None


def test_id_then_name_prompts_only_for_the_missing_name():
    student = _student(onboarding_state=onboarding.AWAITING_IDENTITY)

    reply, _, _ = onboarding.step(student, "905004466")
    assert student.id_number == "905004466"
    assert student.onboarding_state == onboarding.AWAITING_NAME
    assert "full name" in reply

    reply, _, _ = onboarding.step(student, "Mary Mahoi")
    assert student.onboarding_state == onboarding.COMPLETE
    assert student.full_name == "Mary Mahoi"
    assert "905004466" in reply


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


def test_name_without_id_is_saved_and_id_is_requested():
    student = _student(onboarding_state=onboarding.AWAITING_IDENTITY)

    reply, _, _ = onboarding.step(student, "John Bangura")

    assert student.full_name == "John Bangura"
    assert student.onboarding_state == onboarding.AWAITING_IDENTITY
    assert "Thanks, John" in reply
