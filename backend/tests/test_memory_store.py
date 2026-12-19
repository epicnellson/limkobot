from datetime import datetime, timedelta, timezone

from app.services import memory_store


PHONE = "+232760000111"


def setup_function(_):
    memory_store.reset()


def _add_log(student_id, text, sender="bot", minutes_ago=0):
    log = memory_store._log_message(student_id, text, sender=sender)
    stamp = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    log["timestamp"] = stamp.isoformat()
    return log


def test_recent_history_orders_oldest_first_and_labels_speakers():
    student = memory_store.get_or_create_student(PHONE)
    _add_log(student["student_id"], "Hi", sender="user", minutes_ago=3)
    _add_log(student["student_id"], "Hello, how can I help?", minutes_ago=2)
    _add_log(student["student_id"], "What are the fees?", sender="user", minutes_ago=1)

    history = memory_store.recent_history(PHONE)

    assert history.splitlines() == [
        "Student: Hi",
        "LimkoBot: Hello, how can I help?",
        "Student: What are the fees?",
    ]


def test_recent_history_drops_expired_and_limits_count():
    student = memory_store.get_or_create_student(PHONE)
    _add_log(student["student_id"], "old message", sender="user", minutes_ago=45)
    for index in range(8):
        _add_log(student["student_id"], f"message {index}", sender="user")

    lines = memory_store.recent_history(PHONE).splitlines()

    assert len(lines) == memory_store.HISTORY_MESSAGE_LIMIT
    assert lines[0] == "Student: message 2"
    assert "old message" not in "\n".join(lines)


def test_recent_history_truncates_long_messages_and_skips_blank():
    student = memory_store.get_or_create_student(PHONE)
    _add_log(student["student_id"], "x" * 900, sender="user")
    _add_log(student["student_id"], "   ", sender="user")

    history = memory_store.recent_history(PHONE)

    assert history == "Student: " + "x" * memory_store.HISTORY_MESSAGE_CHARS


def test_recent_history_returns_none_without_student():
    assert memory_store.recent_history("+232799999999") is None


def test_ask_passes_previous_history_to_reply_engine(monkeypatch):
    captured = {}

    def fake_select(message_text, last_intent=None, student=None,
                    conversation_history=None):
        captured["history"] = conversation_history
        return "Noted: " + message_text, "fees", "rule"

    monkeypatch.setattr(memory_store.reply_engine, "select_reply", fake_select)

    memory_store.ask(PHONE, "How much are the fees?")
    memory_store.ask(PHONE, "And for business?")

    assert captured["history"] == (
        "Student: How much are the fees?\nLimkoBot: Noted: How much are the fees?"
    )


def test_recent_history_respects_total_character_budget():
    student = memory_store.get_or_create_student(PHONE)
    for index in range(6):
        _add_log(student["student_id"], f"{index}-" + "y" * 500, sender="user")

    history = memory_store.recent_history(PHONE)
    lines = history.splitlines()

    assert len(history) <= memory_store.HISTORY_TOTAL_CHARS
    assert lines[-1].startswith("Student: 5-")
    assert lines[0] != "Student: 0-" + "y" * memory_store.HISTORY_MESSAGE_CHARS
    assert len(lines) >= 2
