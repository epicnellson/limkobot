import pytest

from app.services import chat_store, onboarding, reply_engine, memory_store


@pytest.fixture(autouse=True)
def _reset_stub():
    memory_store.reset()
    yield
    memory_store.reset()


def test_falls_back_to_memory_when_database_missing(monkeypatch):
    monkeypatch.setattr(chat_store, "SessionLocal", None)

    result = chat_store.answer_message("155501234567", "1")

    assert result["persisted"] is False
    assert result["routing"] == "menu"
    assert "Anything else" in result["bot_message"]["message_text"]


def test_database_available_reflects_session_maker(monkeypatch):
    monkeypatch.setattr(chat_store, "SessionLocal", object)
    assert chat_store.database_available() is True

    monkeypatch.setattr(chat_store, "SessionLocal", None)
    assert chat_store.database_available() is False


def test_quick_reply_without_database_uses_rules(monkeypatch):
    monkeypatch.setattr(chat_store, "SessionLocal", None)

    reply, intent, routing = chat_store.quick_reply("155501234567", "Hi")

    assert "Limkokwing" in reply
    assert intent == "greeting"
    assert routing == "rule"


def test_record_exchange_without_database_is_noop(monkeypatch):
    monkeypatch.setattr(chat_store, "SessionLocal", None)

    assert chat_store.record_exchange("155501234567", "Hi", "Hello", "greeting", "rule") is False


def test_stub_tracks_topic_and_continues_on_yes(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query, **kwargs: None)
    memory_store.reset()

    first = memory_store.ask("155501234567", "How much are the fees?")
    assert first["bot_message"]["intent_type"] == "fees"

    second = memory_store.ask("155501234567", "yes")

    assert second["routing"] == "followup"
    assert second["bot_message"]["intent_type"] == "fees"
    assert "couldn't find" in second["bot_message"]["message_text"]
    assert "reply YES" in second["bot_message"]["message_text"]


def test_quick_reply_without_database_continues_topic(monkeypatch):
    monkeypatch.setattr(chat_store, "SessionLocal", None)
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)

    chat_store.quick_reply("155501234567", "How much are the fees?")
    reply, intent, routing = chat_store.quick_reply("155501234567", "yes")

    assert routing == "followup"
    assert intent == "fees"
    assert "couldn't find" in reply


class _SilentSession:
    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


class _Student:
    full_name = None
    programme = None
    id_number = None
    otp_verified = True
    onboarding_state = onboarding.COMPLETE


def test_personal_reply_name_returns_triple():
    student = _Student()
    student.full_name = "Alice Banda"

    reply = chat_store._personal_reply(None, student, "what is my name")

    assert reply is not None
    assert reply[0].startswith("Your name is Alice.")
    assert reply[1:] == ("personal", "personal")


def test_personal_reply_routes_faculty_questions(monkeypatch):
    from app.services import class_lookup, faculty_service

    monkeypatch.setattr(class_lookup, "ensure_identity", lambda db, student: None)
    monkeypatch.setattr(
        class_lookup, "apply_correction", lambda db, student, text: None
    )
    monkeypatch.setattr(
        faculty_service,
        "question_reply",
        lambda db, text, student=None: ("Faculties here", "faculty", "faculty"),
    )
    student = _Student()

    reply = chat_store._personal_reply(None, student, "who is the HOD of DICT")

    assert reply == ("Faculties here", "faculty", "faculty")


def test_personal_reply_hides_an_unverified_roster_name(monkeypatch):
    from app.services import verification

    monkeypatch.setattr(
        verification,
        "start_verification",
        lambda *_args, **_kwargs: ("handoff", "Please wait for staff."),
    )
    student = _Student()
    student.full_name = "Alice Banda"
    student.id_number = "905004466"
    student.otp_verified = False
    student.registered_phone = None
    student.phone_number = "23225000000"
    student.wa_id = None

    reply = chat_store._personal_reply(None, student, "what is my name")

    assert reply == ("Please wait for staff.", "personal", "personal")


def test_personal_reply_unknown_name_asks_and_starts_capture():
    student = _Student()

    reply = chat_store._personal_reply(None, student, "what is my name")

    assert reply is not None
    assert "don't have your name saved" in reply[0]
    assert student.onboarding_state == onboarding.AWAITING_NAME


def test_personal_reply_timetable_is_returned_unchanged(monkeypatch):
    monkeypatch.setattr(
        chat_store.timetable_lookup, "is_timetable_question", lambda _text: True
    )
    monkeypatch.setattr(
        chat_store.timetable_lookup,
        "answer",
        lambda _db, _student, _text: ("Timetable text", "timetable", "timetable"),
    )

    reply = chat_store._personal_reply(None, _Student(), "when are my classes")

    assert reply == ("Timetable text", "timetable", "timetable")


def test_personal_reply_routes_exam_questions(monkeypatch):
    monkeypatch.setattr(
        chat_store.exam_lookup, "is_exam_question", lambda _text: True
    )
    monkeypatch.setattr(
        chat_store.exam_lookup,
        "answer",
        lambda _db, _student, _text: ("Exam text", "exam_schedule", "exam"),
    )

    reply = chat_store._personal_reply(None, _Student(), "my exam schedule")

    assert reply == ("Exam text", "exam_schedule", "exam")


def test_personal_reply_menu_two_returns_exam_schedule(monkeypatch):
    monkeypatch.setattr(
        chat_store.exam_lookup, "is_exam_question", lambda _text: False
    )
    monkeypatch.setattr(
        chat_store.exam_lookup,
        "answer",
        lambda _db, _student, _text: ("Exam text", "exam_schedule", "exam"),
    )

    reply = chat_store._personal_reply(None, _Student(), "2.")

    assert reply == ("Exam text", "exam_schedule", "exam")


def test_personal_reply_pending_exam_accepts_programme_hint(monkeypatch):
    monkeypatch.setattr(
        chat_store.exam_lookup,
        "answer_hint",
        lambda _db, _student, _text: ("Exam text", "exam_schedule", "exam"),
    )

    reply = chat_store._personal_reply(
        None, _Student(), "Diploma in Business Administration", "exam_schedule"
    )

    assert reply == ("Exam text", "exam_schedule", "exam")


def test_database_quick_reply_returns_flat_triple_for_class(monkeypatch):
    """Regression: the class reply was being wrapped twice and sent as text."""
    monkeypatch.setattr(chat_store, "SessionLocal", lambda: _SilentSession())
    monkeypatch.setattr(chat_store, "_last_intent", lambda _db, _phone: None)
    monkeypatch.setattr(
        chat_store,
        "_get_or_create_student",
        lambda _db, _phone: (_Student(), False),
    )

    reply, last_intent = chat_store._database_quick_reply(
        "155501234567", "what class am i"
    )

    assert last_intent is None
    assert reply == (onboarding.NEED_ID, "class_lookup", "class")


def test_clean_text_strips_control_bytes_but_keeps_layout():
    cleaned = chat_store.clean_text("hello\x00\x01 wor\x02ld\nnext\tline")

    assert cleaned == "hello world\nnext\tline"


def test_clean_text_caps_stored_length():
    assert len(chat_store.clean_text("a" * 5000)) == chat_store.MAX_STORED_TEXT_CHARS


def test_unanswered_question_yes_opens_support_ticket(monkeypatch):
    from app.services import support_service

    phone = "155501234567"
    monkeypatch.setattr(chat_store, "SessionLocal", lambda: _SilentSession())
    monkeypatch.setattr(chat_store, "_last_intent", lambda _db, _phone: "admissions")
    monkeypatch.setattr(
        chat_store,
        "_get_or_create_student",
        lambda _db, _phone: (_Student(), False),
    )
    monkeypatch.setattr(
        chat_store,
        "_pop_unanswered",
        lambda _db, _phone: "Do you accept late applications?",
    )
    opened = []
    monkeypatch.setattr(
        support_service,
        "open_support_ticket",
        lambda phone, text: opened.append((phone, text)) or "ticket-1",
    )

    reply, last_intent = chat_store._database_quick_reply(phone, "yes")

    assert reply[0] == reply_engine.SUPPORT_OFFER_CONFIRM_TEXT
    assert reply[1] == "support"
    assert opened == [(phone, "Do you accept late applications?")]
    assert last_intent == "admissions"


def test_unanswered_question_new_message_does_not_open_ticket(monkeypatch):
    from app.services import support_service

    phone = "155501234567"
    monkeypatch.setattr(chat_store, "SessionLocal", lambda: _SilentSession())
    monkeypatch.setattr(chat_store, "_last_intent", lambda _db, _phone: None)
    monkeypatch.setattr(
        chat_store,
        "_get_or_create_student",
        lambda _db, _phone: (_Student(), False),
    )
    monkeypatch.setattr(
        chat_store,
        "_pop_unanswered",
        lambda _db, _phone: "Do you accept late applications?",
    )
    opened = []
    monkeypatch.setattr(
        support_service,
        "open_support_ticket",
        lambda phone, text: opened.append((phone, text)) or "ticket-1",
    )
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query, **kwargs: None)
    monkeypatch.setattr(reply_engine, "llm_answer", lambda _text: None)
    monkeypatch.setattr(chat_store, "_recent_history", lambda _db, _phone: None)

    reply, _ = chat_store._database_quick_reply(phone, "How do I apply?")

    assert reply[1] != "support"
    assert opened == []


def test_database_failure_does_not_hand_personal_questions_to_the_llm(monkeypatch):
    phone = "155501234567"
    with chat_store._known_lock:
        chat_store._known_numbers.add(phone)
    monkeypatch.setattr(chat_store, "SessionLocal", object)
    monkeypatch.setattr(chat_store, "_database_quick_reply", lambda *a, **k: None)

    reply, intent, routing = chat_store.quick_reply(phone, "What is my timetable?")

    assert "could not reach student records" in reply
    assert routing == "error"
    assert intent is None
