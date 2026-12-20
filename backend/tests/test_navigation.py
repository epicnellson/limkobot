"""Persisted conversation navigation (Part D1)."""

from datetime import datetime, timedelta, timezone

import pytest

from app.services import (
    chat_store,
    finance_service,
    memory_store,
    navigation,
    onboarding,
    reply_engine,
    state_store,
    student_store,
    timing,
    verification,
)


@pytest.fixture(autouse=True)
def _reset():
    memory_store.reset()
    state_store.reset_local()
    timing.set_message_id(None)
    yield
    memory_store.reset()
    state_store.reset_local()
    timing.set_message_id(None)


class _Student:
    full_name = "Alice Banda"
    phone_number = "23225000000"
    wa_id = "23225000000"
    registered_phone = None
    id_number = None
    otp_verified = False
    onboarding_state = onboarding.COMPLETE
    pending_intent = None
    programme = None
    semester = None


def _stack(phone):
    state = state_store.get(phone)
    return list(navigation.frames(state))


def _menu_frame():
    return {"screen": "menu", "flow": "menu", "key": None}


def test_command_parsing_is_whole_message_only():
    assert navigation.classify_command("back") == "back"
    assert navigation.classify_command("  Go Back! ") == "back"
    assert navigation.classify_command("previous") == "back"
    assert navigation.classify_command("cancel") == "cancel"
    assert navigation.classify_command("Stop.") == "cancel"
    assert navigation.classify_command("never mind") == "cancel"
    assert navigation.classify_command("resume") == "resume"
    assert navigation.classify_command("Continue") == "resume"

    for partial in (
        "please go back",
        "back to fees",
        "cancel my fees",
        "stop sending me messages",
        "resume my application",
        "can I continue",
        "",
    ):
        assert navigation.classify_command(partial) is None


def test_frames_store_keys_only_and_cap_depth():
    phone = "23225000000"
    for index in range(10):
        navigation.push(
            None,
            phone,
            {"screen": "content", "flow": "content", "key": f"key_{index}"},
        )

    stack = _stack(phone)
    assert len(stack) == navigation.MAX_DEPTH == 8
    assert [frame["key"] for frame in stack] == [f"key_{i}" for i in range(2, 10)]
    for frame in stack:
        assert set(frame) == {"screen", "flow", "key"}
        assert phone not in str(frame)

    # Free text, phone numbers and extra fields are never persisted.
    rejected = navigation.push(
        None,
        phone,
        {
            "screen": "23225000000",
            "flow": "my name is Alice",
            "key": "+232 76 000000",
            "text": "secret",
        },
    )
    assert rejected is None
    assert len(_stack(phone)) == navigation.MAX_DEPTH
    assert all(phone not in str(frame) for frame in _stack(phone))


def test_back_at_root_and_back_to_menu():
    phone = "23225000000"
    student = _Student()

    reply = navigation.handle(None, phone, student, "back")
    assert reply[0] == navigation.ROOT_TEXT
    assert "start of the menu" in reply[0]

    navigation.push(None, phone, _menu_frame())
    reply = navigation.handle(None, phone, student, "go back")
    assert reply[0] == reply_engine.WELCOME_TEXT
    assert _stack(phone) == []


def test_back_pops_current_and_rerenders_previous(tmp_path, monkeypatch):
    phone = "23225000000"
    student = _Student()
    navigation.push(None, phone, _menu_frame())
    navigation.push(None, phone, {"screen": "content", "flow": "content", "key": "fees"})

    reply = navigation.handle(None, phone, student, "back")

    assert reply == (reply_engine.WELCOME_TEXT, "menu", "menu")
    assert _stack(phone) == [{"screen": "menu", "flow": "menu", "key": None}]

    calls = []
    monkeypatch.setattr(
        finance_service,
        "menu_reply",
        lambda student=None, db=None: calls.append("finance") or "Finance balance NLE 0.00",
    )
    navigation.push(
        None, phone, {"screen": "finance", "flow": "finance", "key": "finance"}
    )
    navigation.push(None, phone, _menu_frame())

    reply = navigation.handle(None, phone, student, "back")

    assert reply[0] == "Finance balance NLE 0.00"
    assert calls == ["finance"]
    assert _stack(phone)[-1]["screen"] == "finance"


def test_back_rerenders_faculty_and_content(monkeypatch):
    phone = "23225000000"
    student = _Student()
    navigation.push(None, phone, _menu_frame())
    navigation.push(None, phone, {"screen": "faculty", "flow": "faculty", "key": "faculty"})
    navigation.push(None, phone, {"screen": "content", "flow": "content", "key": "hackathon"})

    from app.services import faculty_service

    monkeypatch.setattr(
        faculty_service, "menu_reply", lambda student=None: "Faculty directory"
    )
    reply = navigation.handle(None, phone, student, "back")
    assert reply[0] == "Faculty directory"
    assert _stack(phone)[-1]["screen"] == "faculty"

    monkeypatch.setattr(
        reply_engine,
        "_rag_call",
        lambda query, student=None, history=None: "Grounded fees answer",
    )
    navigation.push(
        None, phone, {"screen": "content", "flow": "content", "key": "fees"}
    )
    navigation.push(None, phone, _menu_frame())

    reply = navigation.handle(None, phone, student, "back")
    assert reply == ("Grounded fees answer", "fees", "menu")
    assert _stack(phone)[-1] == {
        "screen": "content",
        "flow": "content",
        "key": "fees",
    }


def test_cancel_active_flow_clears_stack_pending_and_otps(monkeypatch):
    phone = "23225000000"
    student = _Student()
    student.pending_intent = "finance"
    navigation.push(None, phone, _menu_frame())

    from app.services import memory_store as ms

    monkeypatch.setattr(student_store, "database_available", lambda: False)
    ms.request_otp(phone)
    assert ms.get_active_otp(phone)["used"] is False
    ms.add_whatsapp_verification(
        phone,
        "905004466",
        "hash",
        datetime.now(timezone.utc) + timedelta(minutes=5),
        datetime.now(timezone.utc),
    )
    assert ms.whatsapp_verifications()[0]["used"] is False

    reply = navigation.handle(None, phone, student, "cancel")

    assert reply[0] == navigation.CANCELLED_TEXT == "Cancelled. Nothing was changed."
    assert _stack(phone) == []
    assert student.pending_intent is None
    assert ms.get_active_otp(phone)["used"] is True
    assert ms.whatsapp_verifications()[0]["used"] is True


def test_cancel_without_active_flow_falls_through():
    phone = "23225000000"
    student = _Student()

    assert navigation.handle(None, phone, student, "cancel") is None


def test_resume_rerenders_top_frame_within_ttl(monkeypatch):
    phone = "23225000000"
    student = _Student()
    navigation.push(None, phone, _menu_frame())
    navigation.push(
        None, phone, {"screen": "content", "flow": "content", "key": "fees"}
    )
    monkeypatch.setattr(
        reply_engine,
        "_rag_call",
        lambda query, student=None, history=None: "Grounded fees answer",
    )
    timing.set_message_id("resume-1")
    reply = navigation.handle(None, phone, student, "resume")

    assert reply == ("Grounded fees answer", "fees", "menu")
    assert state_store.get(phone).data["last_nav_message_id"] == "resume-1"

    # Expired state (past the 24h TTL) cannot be resumed.
    state_store._memory._rows[phone].expires_at = datetime.now(
        timezone.utc
    ) - timedelta(seconds=1)
    assert navigation.handle(None, phone, student, "resume") is None


def test_resume_pending_intent_rechecks_identity(monkeypatch):
    phone = "23225000000"
    student = _Student()
    student.pending_intent = "finance"
    state_store.transition(phone, state_store.IN_FLOW, last_intent="finance")
    calls = []

    def fake_menu_reply(student=None, db=None):
        calls.append((student, db))
        return finance_service.VERIFY_PROMPT

    monkeypatch.setattr(finance_service, "menu_reply", fake_menu_reply)

    reply = navigation.handle(None, phone, student, "continue")

    assert reply[0] == finance_service.VERIFY_PROMPT
    assert calls == [(student, None)]


def test_resume_pending_intent_answers_exam(monkeypatch):
    phone = "23225000000"
    student = _Student()
    student.pending_intent = "exam_schedule"
    state_store.transition(phone, state_store.IN_FLOW, last_intent="exam_schedule")
    monkeypatch.setattr(
        onboarding,
        "_resume_pending",
        lambda db, student: ("Exam timetable", "exam_schedule", "exam"),
    )

    reply = navigation.handle(None, phone, student, "resume")

    assert reply == ("Exam timetable", "exam_schedule", "exam")


def test_resume_with_nothing_to_resume_falls_through():
    phone = "23225000000"
    student = _Student()
    state_store.transition(phone, state_store.FREE_CHAT)

    assert navigation.handle(None, phone, student, "resume") is None

    # No state at all (expired) with a stale pending flag also falls through.
    state_store.reset_local()
    student.pending_intent = "finance"
    assert navigation.handle(None, phone, student, "resume") is None


def test_message_id_idempotency(monkeypatch):
    phone = "23225000000"
    student = _Student()
    navigation.push(None, phone, _menu_frame())
    navigation.push(None, phone, {"screen": "finance", "flow": "finance", "key": "finance"})

    first = navigation.handle(None, phone, student, "back", message_id="m1")
    version = state_store.get(phone).version
    second = navigation.handle(None, phone, student, "back", message_id="m1")

    assert first == second == (reply_engine.WELCOME_TEXT, "menu", "menu")
    assert _stack(phone) == [{"screen": "menu", "flow": "menu", "key": None}]
    assert state_store.get(phone).version == version

    # The same message id read from the timing context is also honoured.
    timing.set_message_id("m2")
    first_ctx = navigation.handle(None, phone, student, "back")
    second_ctx = navigation.handle(None, phone, student, "back")
    assert first_ctx == second_ctx == (reply_engine.WELCOME_TEXT, "menu", "menu")
    assert _stack(phone) == []
    assert state_store.get(phone).data["last_nav_message_id"] == "m2"

    timing.set_message_id("m3")
    root_first = navigation.handle(None, phone, student, "back")
    root_dup = navigation.handle(None, phone, student, "back")
    assert root_first == root_dup
    assert root_first[0] == navigation.ROOT_TEXT
    assert state_store.get(phone).data["last_nav_message_id"] == "m3"


def test_ordering_after_onboarding_step_before_personal_reply(monkeypatch):
    from tests.test_chat_store import _SilentSession

    phone = "155501234567"
    monkeypatch.setattr(chat_store, "SessionLocal", lambda: _SilentSession())
    monkeypatch.setattr(chat_store, "_last_intent", lambda _db, _phone: None)
    monkeypatch.setattr(
        chat_store,
        "_get_or_create_student",
        lambda _db, _phone: (_Student(), False),
    )
    order = []
    monkeypatch.setattr(
        onboarding,
        "step",
        lambda student, text, db=None: order.append("onboarding")
        or ("Code verified", "onboarding", "onboarding"),
    )
    monkeypatch.setattr(
        navigation,
        "handle",
        lambda *a, **k: order.append("navigation") or None,
    )

    reply, _ = chat_store._database_quick_reply(phone, "back")

    assert reply == ("Code verified", "onboarding", "onboarding")
    assert order == ["onboarding"]

    order.clear()
    monkeypatch.setattr(onboarding, "step", lambda *a, **k: None)
    monkeypatch.setattr(
        navigation,
        "handle",
        lambda *a, **k: order.append("navigation")
        or ("Back reply", "menu", "menu"),
    )
    monkeypatch.setattr(
        chat_store,
        "_personal_reply",
        lambda *a, **k: order.append("personal") or ("Personal", None, "personal"),
    )

    reply, _ = chat_store._database_quick_reply(phone, "back")

    assert reply == ("Back reply", "menu", "menu")
    assert order == ["navigation"]


def test_memory_quick_reply_records_menu_frames(monkeypatch):
    phone = "155501234567"
    monkeypatch.setattr(chat_store, "SessionLocal", None)
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda *a, **k: None)
    monkeypatch.setattr(reply_engine, "llm_answer", lambda *a, **k: None)

    chat_store.quick_reply(phone, "1")

    assert _stack(phone)[-1] == {
        "screen": "content",
        "flow": "content",
        "key": "fees",
    }

    # "back" returns to the menu instead of being handled as a menu keyword.
    reply, intent, routing = chat_store.quick_reply(phone, "back")
    assert reply == reply_engine.WELCOME_TEXT
    assert (intent, routing) == ("menu", "menu")
    assert _stack(phone) == []


def test_invalidate_pending_helpers_return_counts():
    phone = "23225000000"
    memory_store.request_otp(phone)
    assert student_store.invalidate_pending_otps(phone, db=None) == 1
    assert memory_store.get_active_otp(phone)["used"] is True

    now = datetime.now(timezone.utc)
    memory_store.add_whatsapp_verification(
        phone, "905004466", "hash", now + timedelta(minutes=5), now
    )
    assert verification.invalidate_pending(None, phone) == 1
    assert memory_store.whatsapp_verifications()[0]["used"] is True
