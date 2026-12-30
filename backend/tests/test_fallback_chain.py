"""Phase 2C fallback chain: clarify once with quick replies, then offer support."""

from app.routers import webhook
from app.services import chat_store, job_worker, reply_engine, state_store, whatsapp_service


def test_fallback_chain_reply_clarifies_first_then_offers_support():
    first = reply_engine.fallback_chain_reply(0)
    assert first == (
        reply_engine.FALLBACK_CLARIFY_TEXT,
        "clarify",
        "clarify",
    )
    assert "Reply a number:" not in first[0]

    second = reply_engine.fallback_chain_reply(1)
    assert second[0] == reply_engine.SUPPORT_OFFER_TEXT
    assert second[2] == "rag"

    third = reply_engine.fallback_chain_reply(2)
    assert third[0] == reply_engine.SUPPORT_OFFER_TEXT


def test_suggestion_buttons_map_back_to_questions():
    for button_id, _title in reply_engine.FALLBACK_SUGGESTIONS:
        assert reply_engine.suggestion_query(button_id)
    assert reply_engine.suggestion_query("topic_fees") == "How much are the fees?"
    assert reply_engine.suggestion_query("unknown") is None


def test_memory_fallback_clarifies_then_offers_support_and_resets(monkeypatch):
    monkeypatch.setattr(chat_store, "SessionLocal", None)
    phone = "232760000020"
    replies = [
        (reply_engine.FALLBACK_TEXT, None, "rag"),
        (reply_engine.FALLBACK_TEXT, None, "rag"),
        ("Here are the fees.", None, "rag"),
    ]
    monkeypatch.setattr(
        reply_engine, "select_reply", lambda *a, **k: replies.pop(0)
    )

    first = chat_store.quick_reply(phone, "some question")
    assert first[0] == reply_engine.FALLBACK_CLARIFY_TEXT
    assert first == (reply_engine.FALLBACK_CLARIFY_TEXT, "clarify", "clarify")
    assert state_store.get(phone).data["fallback_misses"] == 1

    second = chat_store.quick_reply(phone, "another unclear question")
    assert second[0] == reply_engine.SUPPORT_OFFER_TEXT
    assert second[1] is None
    assert state_store.get(phone).data["fallback_misses"] == 2

    third = chat_store.quick_reply(phone, "How much are the fees?")
    assert third[0] == "Here are the fees."
    assert state_store.get(phone).data["fallback_misses"] == 0


def test_generic_fallback_detection_covers_support_offer():
    assert reply_engine.is_generic_fallback(reply_engine.SUPPORT_OFFER_TEXT)
    assert not reply_engine.is_generic_fallback(
        reply_engine.FALLBACK_CLARIFY_TEXT
    )


def test_hello_sends_the_options_list(monkeypatch):
    sent = []

    def fake_list(to_number, body_text, button_title, sections, header_text=None):
        sent.append((to_number, body_text, button_title, sections))
        return {"messages": [{"id": "m1"}]}

    monkeypatch.setattr(webhook.whatsapp_service, "send_list", fake_list)
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_message",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("text should not send")),
    )
    monkeypatch.setattr(
        webhook.chat_store,
        "quick_reply",
        lambda *a, **k: (reply_engine.WELCOME_TEXT, "greeting", "greeting"),
    )
    monkeypatch.setattr(webhook.chat_store, "record_exchange", lambda *a, **k: None)
    monkeypatch.setattr(webhook.support_service, "bot_is_paused", lambda *a, **k: False)

    webhook.process_message("155501234566", "hello")

    assert sent == [
        (
            "155501234566",
            reply_engine.WELCOME_TEXT,
            "See options",
            [{"title": "Topics", "rows": webhook.menu_service.list_rows()}],
        )
    ]


def test_clarify_reply_is_sent_with_the_options_list(monkeypatch):
    sent = {}

    def fake_list(to_number, body_text, button_title, sections, header_text=None):
        sent["to"] = to_number
        sent["body"] = body_text
        sent["button"] = button_title
        sent["sections"] = sections
        return {"messages": [{"id": "m1"}]}

    monkeypatch.setattr(webhook.whatsapp_service, "send_list", fake_list)
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_message",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("text should not send")),
    )
    monkeypatch.setattr(
        webhook.chat_store,
        "quick_reply",
        lambda *a, **k: (
            reply_engine.FALLBACK_CLARIFY_TEXT,
            "clarify",
            "clarify",
        ),
    )
    monkeypatch.setattr(webhook.chat_store, "record_exchange", lambda *a, **k: None)
    monkeypatch.setattr(webhook.support_service, "bot_is_paused", lambda *a, **k: False)

    webhook.process_message("155501234567", "something unclear")

    assert sent["to"] == "155501234567"
    assert sent["body"] == reply_engine.FALLBACK_CLARIFY_TEXT
    assert sent["button"] == "See options"
    assert sent["sections"] == [
        {"title": "Topics", "rows": webhook.menu_service.list_rows()}
    ]


def test_clarify_falls_back_to_topics_text_when_list_unavailable(monkeypatch):
    sent = []
    monkeypatch.setattr(
        webhook.whatsapp_service, "send_list", lambda *a, **k: None
    )
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_message",
        lambda to_number, text: sent.append((to_number, text)),
    )
    monkeypatch.setattr(
        webhook.chat_store,
        "quick_reply",
        lambda *a, **k: (
            reply_engine.CLARIFY_TEXT,
            None,
            "clarify",
        ),
    )
    monkeypatch.setattr(webhook.chat_store, "record_exchange", lambda *a, **k: None)
    monkeypatch.setattr(webhook.support_service, "bot_is_paused", lambda *a, **k: False)

    webhook.process_message("155501234568", "hmm")

    topics = ", ".join(
        str(item["title"]) for item in webhook.menu_service.menu_items()
    )
    assert sent == [
        (
            "155501234568",
            f"{reply_engine.CLARIFY_TEXT}\n\nTopics: {topics}",
        )
    ]


def test_audio_clarify_does_not_send_buttons(monkeypatch):
    sent = []
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_buttons",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no buttons for audio")),
    )
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_message",
        lambda to_number, text: sent.append((to_number, text)),
    )
    monkeypatch.setattr(
        webhook.chat_store,
        "quick_reply",
        lambda *a, **k: (
            reply_engine.FALLBACK_CLARIFY_TEXT,
            "clarify",
            "clarify",
        ),
    )
    monkeypatch.setattr(webhook.chat_store, "record_exchange", lambda *a, **k: None)
    monkeypatch.setattr(webhook.support_service, "bot_is_paused", lambda *a, **k: False)

    result = webhook._answer_and_persist(
        "155501234569", "unclear voice note", input_type="audio"
    )

    assert result is not None
    assert sent == [("155501234569", reply_engine.FALLBACK_CLARIFY_TEXT)]


def test_build_job_payload_maps_button_choice_to_question():
    message = {
        "type": "interactive",
        "interactive": {
            "type": "button_reply",
            "button_reply": {"id": "topic_fees", "title": "Fees"},
        },
    }

    payload = webhook._build_job_payload(message, "interactive", "1555", "wamid.1")

    assert payload["message_type"] == "interactive"
    assert payload["text"] == "How much are the fees?"


def test_build_job_payload_uses_title_for_other_buttons():
    message = {
        "type": "interactive",
        "interactive": {
            "type": "button_reply",
            "button_reply": {"id": "other", "title": "Campus map"},
        },
    }

    payload = webhook._build_job_payload(message, "interactive", "1555", "wamid.2")

    assert payload["text"] == "Campus map"


def test_job_worker_dispatches_interactive_as_text(monkeypatch):
    calls = []
    monkeypatch.setattr(
        webhook,
        "_process_text",
        lambda from_number, text, message_id: calls.append(
            (from_number, text, message_id)
        ),
    )
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "mark_read_with_typing",
        lambda message_id: calls.append(("typing", message_id)),
    )

    job_worker.dispatch_job(
        job_worker.job_queue.KIND_WHATSAPP_MESSAGE,
        {
            "message_id": "wamid.3",
            "from_number": "1555",
            "message_type": "interactive",
            "text": "How much are the fees?",
        },
    )

    assert calls == [
        ("typing", "wamid.3"),
        ("1555", "How much are the fees?", "wamid.3"),
    ]


def test_send_buttons_builds_interactive_payload(monkeypatch):
    payloads = []

    class _Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"messages": [{"id": "m1"}]}

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            payloads.append((url, headers, json))
            return _Response()

    monkeypatch.setattr(whatsapp_service, "_credentials", lambda: ("phone-id", "token"))
    monkeypatch.setattr(whatsapp_service.httpx, "Client", _Client)

    result = whatsapp_service.send_buttons(
        "155501234567",
        "Choose a topic",
        [
            ("topic_fees", "Fees"),
            ("topic_exam_schedule", "Exam schedule"),
            ("topic_registration", "Registration"),
            ("ignored", "Fourth"),
        ],
        footer="LimkoBot",
    )

    assert result == {"messages": [{"id": "m1"}]}
    url, headers, body = payloads[0]
    assert url.endswith("/phone-id/messages")
    assert headers["Authorization"] == "Bearer token"
    assert body["type"] == "interactive"
    interactive = body["interactive"]
    assert interactive["type"] == "button"
    assert interactive["body"]["text"] == "Choose a topic"
    assert interactive["footer"]["text"] == "LimkoBot"
    assert interactive["action"]["buttons"][0] == {
        "type": "reply",
        "reply": {"id": "topic_fees", "title": "Fees"},
    }
    assert len(interactive["action"]["buttons"]) == 3


def test_send_buttons_skips_without_text_or_buttons(monkeypatch):
    monkeypatch.setattr(whatsapp_service, "_credentials", lambda: ("phone-id", "token"))
    assert whatsapp_service.send_buttons("1555", "  ", [("a", "A")]) is None
    assert whatsapp_service.send_buttons("1555", "Hello", []) is None
