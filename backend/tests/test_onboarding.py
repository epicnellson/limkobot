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


def test_parse_identity_strips_trailing_punctuation():
    _, student_id = onboarding.parse_identity("90500)))))")
    assert student_id == "90500"
