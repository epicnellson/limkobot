import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from app.routers import webhook
from main import app


@pytest.fixture(autouse=True)
def _clear_dedupe():
    from app.services import rate_limit

    webhook.reset_dedupe()
    rate_limit.reset()
    yield
    webhook.reset_dedupe()
    rate_limit.reset()


MESSAGE_PAYLOAD = {
    "object": "whatsapp_business_account",
    "entry": [
        {
            "id": "102290129340398",
            "changes": [
                {
                    "field": "messages",
                    "value": {
                        "messaging_product": "whatsapp",
                        "metadata": {
                            "display_phone_number": "15551234567",
                            "phone_number_id": "123456789012345",
                        },
                        "contacts": [
                            {"profile": {"name": "Test User"}, "wa_id": "155501234567"}
                        ],
                        "messages": [
                            {
                                "from": "155501234567",
                                "id": "wamid.HBgLPTAwMTcwMzEwNTUyNVUR",
                                "timestamp": "1700000000",
                                "type": "text",
                                "text": {"body": "What programmes do you offer?"},
                            }
                        ],
                    },
                }
            ],
        }
    ],
}

STATUS_PAYLOAD = {
    "object": "whatsapp_business_account",
    "entry": [
        {
            "id": "102290129340398",
            "changes": [
                {
                    "field": "messages",
                    "value": {
                        "messaging_product": "whatsapp",
                        "statuses": [{"status": "sent", "recipient_id": "155501234567"}],
                    },
                }
            ],
        }
    ],
}


def test_verify_success(monkeypatch):
    monkeypatch.setenv("WEBHOOK_VERIFY_TOKEN", "test_verify_token")
    with TestClient(app) as client:
        response = client.get(
            "/webhook/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "test_verify_token",
                "hub.challenge": "9876543210",
            },
        )
    assert response.status_code == 200
    assert response.text == "9876543210"


def test_verify_wrong_token(monkeypatch):
    monkeypatch.setenv("WEBHOOK_VERIFY_TOKEN", "test_verify_token")
    with TestClient(app) as client:
        response = client.get(
            "/webhook/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "not-the-token",
                "hub.challenge": "12345",
            },
        )
    assert response.status_code == 403


def test_verify_missing_token(monkeypatch):
    monkeypatch.delenv("WEBHOOK_VERIFY_TOKEN", raising=False)
    with TestClient(app) as client:
        response = client.get(
            "/webhook/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "",
                "hub.challenge": "12345",
            },
        )
    assert response.status_code == 403


def test_webhook_message(monkeypatch):
    captured = {}

    def fake_process_message(from_number, message_text):
        captured["from"] = from_number
        captured["text"] = message_text

    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setattr(webhook, "process_message", fake_process_message)
    with TestClient(app) as client:
        response = client.post("/webhook/whatsapp", json=MESSAGE_PAYLOAD)
    assert response.status_code == 200
    assert captured["from"] == "155501234567"
    assert captured["text"] == "What programmes do you offer?"


def test_webhook_ignores_other_phone_number(monkeypatch):
    def fake_process_message(from_number, message_text):
        raise AssertionError("process_message should not be called")

    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "1347248705147718")
    monkeypatch.setattr(webhook, "process_message", fake_process_message)
    with TestClient(app) as client:
        response = client.post("/webhook/whatsapp", json=MESSAGE_PAYLOAD)
    assert response.status_code == 200


def test_webhook_ignores_duplicate_delivery(monkeypatch):
    calls = []

    def fake_process_message(from_number, message_text):
        calls.append(message_text)

    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setattr(webhook, "process_message", fake_process_message)
    with TestClient(app) as client:
        first = client.post("/webhook/whatsapp", json=MESSAGE_PAYLOAD)
        second = client.post("/webhook/whatsapp", json=MESSAGE_PAYLOAD)
    assert first.status_code == 200
    assert second.status_code == 200
    assert len(calls) == 1


def test_webhook_rate_limits_sender(monkeypatch):
    calls = []

    def fake_process_message(from_number, message_text):
        calls.append(message_text)

    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setattr(webhook, "process_message", fake_process_message)
    monkeypatch.setattr(webhook.settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(webhook.settings, "RATE_LIMIT_PER_MINUTE", 1)
    monkeypatch.setattr(webhook.settings, "RATE_LIMIT_WINDOW_SECONDS", 60)

    second = json.loads(json.dumps(MESSAGE_PAYLOAD))
    second["entry"][0]["changes"][0]["value"]["messages"][0]["id"] = "wamid.rate-limit-2"

    with TestClient(app) as client:
        first_response = client.post("/webhook/whatsapp", json=MESSAGE_PAYLOAD)
        second_response = client.post("/webhook/whatsapp", json=second)

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert len(calls) == 1


def test_webhook_status_update_no_messages(monkeypatch):
    def fake_process_message(from_number, message_text):
        raise AssertionError("process_message should not be called")

    monkeypatch.setattr(webhook, "process_message", fake_process_message)
    with TestClient(app) as client:
        response = client.post("/webhook/whatsapp", json=STATUS_PAYLOAD)
    assert response.status_code == 200


def test_webhook_empty_body(monkeypatch):
    with TestClient(app) as client:
        response = client.post(
            "/webhook/whatsapp", content=b"", headers={"Content-Type": "application/json"}
        )
    assert response.status_code == 200


def test_process_message_sends_reply(monkeypatch):
    sent = {}

    def fake_send(to_number, text):
        sent["to"] = to_number
        sent["text"] = text

    def fake_quick_reply(phone_number, message_text):
        return "Welcome to Limkokwing University!", None, "menu"

    monkeypatch.setattr(webhook.whatsapp_service, "send_message", fake_send)
    monkeypatch.setattr(webhook.chat_store, "quick_reply", fake_quick_reply)
    monkeypatch.setattr(webhook.chat_store, "record_exchange", lambda *a, **k: None)
    webhook.process_message("155501234567", "Hi")

    assert sent["to"] == "155501234567"
    assert "Limkokwing" in sent["text"]


def test_process_message_survives_send_failure(monkeypatch):
    def failing_send(to_number, text):
        raise RuntimeError("graph api down")

    def fake_quick_reply(phone_number, message_text):
        return "Hello.", None, "menu"

    monkeypatch.setattr(webhook.whatsapp_service, "send_message", failing_send)
    monkeypatch.setattr(webhook.chat_store, "quick_reply", fake_quick_reply)
    monkeypatch.setattr(webhook.chat_store, "record_exchange", lambda *a, **k: None)
    webhook.process_message("155501234567", "Hi")


def test_process_message_ignores_empty_text(monkeypatch):
    def unexpected_send(to_number, text):
        raise AssertionError("should not send for empty text")

    monkeypatch.setattr(webhook.whatsapp_service, "send_message", unexpected_send)
    webhook.process_message("155501234567", "   ")


def test_process_message_skips_repeat_of_same_text_sent_at_once(monkeypatch):
    sent = []
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_message",
        lambda to_number, text: sent.append((to_number, text)),
    )
    monkeypatch.setattr(
        webhook.chat_store,
        "quick_reply",
        lambda *a, **k: ("Welcome to Limkokwing University!", "welcome", "welcome"),
    )
    monkeypatch.setattr(webhook.chat_store, "record_exchange", lambda *a, **k: None)
    monkeypatch.setattr(webhook.support_service, "bot_is_paused", lambda *a, **k: False)

    webhook.process_message("155501234567", "hi")
    webhook.process_message("155501234567", "HI!")

    assert len(sent) == 1
    assert sent[0][1] == "Welcome to Limkokwing University!"


def test_process_message_answers_same_text_after_another_message(monkeypatch):
    sent = []
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_message",
        lambda to_number, text: sent.append(text),
    )
    monkeypatch.setattr(
        webhook.chat_store,
        "quick_reply",
        lambda *a, **k: ("Reply", None, "rule"),
    )
    monkeypatch.setattr(webhook.chat_store, "record_exchange", lambda *a, **k: None)
    monkeypatch.setattr(webhook.support_service, "bot_is_paused", lambda *a, **k: False)

    webhook.process_message("155501234567", "hi")
    webhook.process_message("155501234567", "fees")
    webhook.process_message("155501234567", "hi")

    assert len(sent) == 3


AUDIO_PAYLOAD = {
    "object": "whatsapp_business_account",
    "entry": [
        {
            "id": "102290129340398",
            "changes": [
                {
                    "field": "messages",
                    "value": {
                        "messaging_product": "whatsapp",
                        "metadata": {
                            "display_phone_number": "15551234567",
                            "phone_number_id": "123456789012345",
                        },
                        "messages": [
                            {
                                "from": "155501234567",
                                "id": "wamid.audio.1",
                                "timestamp": "1700000001",
                                "type": "audio",
                                "audio": {
                                    "id": "media-123",
                                    "mime_type": "audio/ogg; codecs=opus",
                                    "voice": True,
                                },
                            }
                        ],
                    },
                }
            ],
        }
    ],
}

IMAGE_PAYLOAD = {
    "object": "whatsapp_business_account",
    "entry": [
        {
            "id": "102290129340398",
            "changes": [
                {
                    "field": "messages",
                    "value": {
                        "messaging_product": "whatsapp",
                        "metadata": {"phone_number_id": "123456789012345"},
                        "messages": [
                            {
                                "from": "155501234567",
                                "id": "wamid.image.1",
                                "type": "image",
                                "image": {
                                    "id": "media-456",
                                    "mime_type": "image/jpeg",
                                    "caption": "Is this fee correct?",
                                },
                            }
                        ],
                    },
                }
            ],
        }
    ],
}


STICKER_PAYLOAD = {
    "object": "whatsapp_business_account",
    "entry": [
        {
            "id": "102290129340398",
            "changes": [
                {
                    "field": "messages",
                    "value": {
                        "messaging_product": "whatsapp",
                        "metadata": {"phone_number_id": "123456789012345"},
                        "messages": [
                            {
                                "from": "155501234567",
                                "id": "wamid.sticker.1",
                                "type": "sticker",
                                "sticker": {
                                    "id": "media-789",
                                    "mime_type": "image/webp",
                                },
                            }
                        ],
                    },
                }
            ],
        }
    ],
}


LOCATION_PAYLOAD = {
    "object": "whatsapp_business_account",
    "entry": [
        {
            "id": "102290129340398",
            "changes": [
                {
                    "field": "messages",
                    "value": {
                        "messaging_product": "whatsapp",
                        "metadata": {"phone_number_id": "123456789012345"},
                        "messages": [
                            {
                                "from": "155501234567",
                                "id": "wamid.location.1",
                                "type": "location",
                                "location": {
                                    "latitude": 8.484,
                                    "longitude": -13.229,
                                    "name": "Freetown",
                                },
                            }
                        ],
                    },
                }
            ],
        }
    ],
}


VIDEO_PAYLOAD = {
    "object": "whatsapp_business_account",
    "entry": [
        {
            "id": "102290129340398",
            "changes": [
                {
                    "field": "messages",
                    "value": {
                        "messaging_product": "whatsapp",
                        "metadata": {"phone_number_id": "123456789012345"},
                        "messages": [
                            {
                                "from": "155501234567",
                                "id": "wamid.video.1",
                                "type": "video",
                                "video": {"id": "media-111", "mime_type": "video/mp4"},
                            }
                        ],
                    },
                }
            ],
        }
    ],
}


def test_webhook_audio_message(monkeypatch):
    captured = {}

    def fake_process_audio(from_number, media_id):
        captured["from"] = from_number
        captured["media_id"] = media_id

    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setattr(webhook, "process_audio_message", fake_process_audio)
    with TestClient(app) as client:
        response = client.post("/webhook/whatsapp", json=AUDIO_PAYLOAD)

    assert response.status_code == 200
    assert captured["from"] == "155501234567"
    assert captured["media_id"] == "media-123"


def test_webhook_unsupported_message_type(monkeypatch):
    captured = {}

    def fake_process_unsupported(from_number, message_type):
        captured["from"] = from_number
        captured["type"] = message_type

    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setattr(webhook, "process_unsupported_message", fake_process_unsupported)
    with TestClient(app) as client:
        response = client.post("/webhook/whatsapp", json=VIDEO_PAYLOAD)

    assert response.status_code == 200
    assert captured["type"] == "video"


def test_webhook_image_message_routes_to_image_handler(monkeypatch):
    captured = {}

    def fake_process_image(from_number, media_id, caption="", mime_hint=""):
        captured["from"] = from_number
        captured["media_id"] = media_id
        captured["caption"] = caption
        captured["mime"] = mime_hint

    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setattr(webhook, "process_image_message", fake_process_image)
    with TestClient(app) as client:
        response = client.post("/webhook/whatsapp", json=IMAGE_PAYLOAD)

    assert response.status_code == 200
    assert captured["from"] == "155501234567"
    assert captured["media_id"] == "media-456"
    assert captured["caption"] == "Is this fee correct?"
    assert captured["mime"] == "image/jpeg"


def test_webhook_sticker_message_routes_to_image_handler(monkeypatch):
    captured = {}

    def fake_process_image(from_number, media_id, caption="", mime_hint=""):
        captured["media_id"] = media_id
        captured["caption"] = caption
        captured["mime"] = mime_hint

    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setattr(webhook, "process_image_message", fake_process_image)
    with TestClient(app) as client:
        response = client.post("/webhook/whatsapp", json=STICKER_PAYLOAD)

    assert response.status_code == 200
    assert captured["media_id"] == "media-789"
    assert captured["caption"] == ""
    assert captured["mime"] == "image/webp"


def test_webhook_location_message_routes_to_location_handler(monkeypatch):
    captured = {}

    def fake_process_location(from_number, location=None):
        captured["from"] = from_number
        captured["location"] = location

    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setattr(webhook, "process_location_message", fake_process_location)
    with TestClient(app) as client:
        response = client.post("/webhook/whatsapp", json=LOCATION_PAYLOAD)

    assert response.status_code == 200
    assert captured["location"]["name"] == "Freetown"


def _capture_media_side_effects(monkeypatch, sent, recorded):
    monkeypatch.setattr(webhook.support_service, "bot_is_paused", lambda _phone: False)
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_message",
        lambda _to, text: sent.update(text=text),
    )

    def fake_record(
        phone_number, user_text, reply, intent_type, routing, input_type="text"
    ):
        recorded.update(
            user_text=user_text,
            reply=reply,
            intent=intent_type,
            routing=routing,
            input_type=input_type,
        )

    monkeypatch.setattr(webhook.chat_store, "record_exchange", fake_record)


def test_process_image_answers_with_vision(monkeypatch):
    sent = {}
    recorded = {}
    _capture_media_side_effects(monkeypatch, sent, recorded)
    monkeypatch.setattr(
        webhook.whatsapp_service, "download_media", lambda _id: (b"img", "image/png")
    )
    captured = {}

    def fake_answer_image(image_bytes, mime_type, caption=""):
        captured["bytes"] = image_bytes
        captured["mime"] = mime_type
        captured["caption"] = caption
        return "It shows the fee schedule: NLE 250."

    monkeypatch.setattr(webhook.llm_service, "answer_image", fake_answer_image)

    webhook.process_image_message("155501234567", "media-456", "What is this?")

    assert captured == {
        "bytes": b"img",
        "mime": "image/png",
        "caption": "What is this?",
    }
    assert "NLE 250" in sent["text"]
    assert recorded["routing"] == "vision"
    assert recorded["intent"] == "image"
    assert recorded["input_type"] == "image"


def test_process_image_uses_caption_when_vision_unavailable(monkeypatch):
    sent = {}
    recorded = {}
    _capture_media_side_effects(monkeypatch, sent, recorded)
    answered = {}
    monkeypatch.setattr(
        webhook.whatsapp_service, "download_media", lambda _id: (b"img", "image/jpeg")
    )
    monkeypatch.setattr(
        webhook.llm_service, "answer_image", lambda *a, **k: None
    )

    def fake_answer_and_persist(from_number, message_text, input_type="text"):
        answered.update(text=message_text, input_type=input_type)

    monkeypatch.setattr(webhook, "_answer_and_persist", fake_answer_and_persist)

    webhook.process_image_message(
        "155501234567", "media-456", "How much are the fees?"
    )

    assert answered == {"text": "How much are the fees?", "input_type": "image"}
    assert sent == {}


def test_process_image_without_caption_or_vision_sends_fallback(monkeypatch):
    sent = {}
    recorded = {}
    _capture_media_side_effects(monkeypatch, sent, recorded)
    monkeypatch.setattr(
        webhook.whatsapp_service, "download_media", lambda _id: (b"img", "image/webp")
    )
    monkeypatch.setattr(
        webhook.llm_service, "answer_image", lambda *a, **k: None
    )

    webhook.process_image_message("155501234567", "media-789")

    assert "couldn't read the text" in sent["text"]
    assert recorded["routing"] == "fallback"


def test_process_image_refusal_transcribes_text_and_routes_it(monkeypatch):
    sent = {}
    recorded = {}
    _capture_media_side_effects(monkeypatch, sent, recorded)
    answered = {}
    monkeypatch.setattr(
        webhook.whatsapp_service, "download_media", lambda _id: (b"img", "image/png")
    )
    monkeypatch.setattr(
        webhook.llm_service,
        "answer_image",
        lambda *a, **k: "I don't understand this image.",
    )
    monkeypatch.setattr(
        webhook.llm_service,
        "extract_image_text",
        lambda image_bytes, mime_type: "How much are the fees?",
    )

    def fake_answer_and_persist(from_number, message_text, input_type="text"):
        answered.update(text=message_text, input_type=input_type)

    monkeypatch.setattr(webhook, "_answer_and_persist", fake_answer_and_persist)

    webhook.process_image_message("155501234567", "media-456")

    assert answered == {"text": "How much are the fees?", "input_type": "image"}
    assert sent == {}


def test_process_image_refusal_combines_caption_and_transcript(monkeypatch):
    sent = {}
    recorded = {}
    _capture_media_side_effects(monkeypatch, sent, recorded)
    answered = {}
    monkeypatch.setattr(
        webhook.whatsapp_service, "download_media", lambda _id: (b"img", "image/png")
    )
    monkeypatch.setattr(
        webhook.llm_service, "answer_image", lambda *a, **k: "I can't read that."
    )
    monkeypatch.setattr(
        webhook.llm_service,
        "extract_image_text",
        lambda image_bytes, mime_type: "Application fee: NLE 250",
    )

    def fake_answer_and_persist(from_number, message_text, input_type="text"):
        answered.update(text=message_text, input_type=input_type)

    monkeypatch.setattr(webhook, "_answer_and_persist", fake_answer_and_persist)

    webhook.process_image_message(
        "155501234567", "media-456", "What does this mean?"
    )

    assert answered["input_type"] == "image"
    assert answered["text"].startswith("What does this mean?")
    assert "Application fee: NLE 250" in answered["text"]
    assert sent == {}


def test_process_text_admin_ack_reacts_without_student_reply(monkeypatch):
    reactions = []
    called = {}
    monkeypatch.setattr(webhook.support_service, "is_admin_phone", lambda _p: True)
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_reaction",
        lambda to, message_id, emoji="\U0001f44d": reactions.append(
            (to, message_id, emoji)
        )
        or {"ok": True},
    )
    monkeypatch.setattr(
        webhook, "process_message", lambda *a: called.update(done=True)
    )

    webhook._process_text("23234094465", "OK", "wamid.1")

    assert reactions == [("23234094465", "wamid.1", "\U0001f44d")]
    assert called == {}


def test_process_text_admin_ack_falls_back_to_text_when_reaction_fails(monkeypatch):
    sends = []
    monkeypatch.setattr(webhook.support_service, "is_admin_phone", lambda _p: True)
    monkeypatch.setattr(
        webhook.whatsapp_service, "send_reaction", lambda *a, **k: None
    )
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_message",
        lambda to, text: sends.append((to, text)),
    )
    monkeypatch.setattr(webhook, "process_message", lambda *a: None)

    webhook._process_text("23234094465", "thanks", "wamid.2")

    assert sends == [("23234094465", "\U0001f44d")]


def test_process_image_records_for_paused_chat(monkeypatch):
    recorded_user = {}
    monkeypatch.setattr(webhook.support_service, "bot_is_paused", lambda _phone: True)
    monkeypatch.setattr(
        webhook.chat_store,
        "record_user_message",
        lambda phone, text, input_type="text": recorded_user.update(
            text=text, input_type=input_type
        ),
    )

    webhook.process_image_message("155501234567", "media-456", "Fees?")

    assert recorded_user == {"text": "Fees?", "input_type": "image"}


def test_process_location_sends_grounded_reply(monkeypatch):
    sent = {}
    recorded = {}
    _capture_media_side_effects(monkeypatch, sent, recorded)
    monkeypatch.setattr(
        webhook.reply_engine,
        "location_reply",
        lambda *a, **k: "Limkokwing is at 51 Regent Road, Freetown.",
    )

    webhook.process_location_message("155501234567", {"latitude": 8.48})

    assert "51 Regent Road" in sent["text"]
    assert recorded["routing"] == "location"
    assert recorded["input_type"] == "location"


def test_process_location_records_for_paused_chat(monkeypatch):
    recorded_user = {}
    monkeypatch.setattr(webhook.support_service, "bot_is_paused", lambda _phone: True)
    monkeypatch.setattr(
        webhook.chat_store,
        "record_user_message",
        lambda phone, text, input_type="text": recorded_user.update(
            text=text, input_type=input_type
        ),
    )

    webhook.process_location_message("155501234567", {"latitude": 8.48})

    assert recorded_user == {"text": "[location]", "input_type": "location"}


def test_process_audio_without_transcription_falls_back_to_text(monkeypatch):
    sent = {}

    def fake_send(to_number, text):
        sent["text"] = text

    monkeypatch.setattr(
        webhook.whatsapp_service, "download_media", lambda _id: (b"audio", "audio/ogg")
    )
    monkeypatch.setattr(webhook.voice_service, "transcribe", lambda *a, **k: None)
    monkeypatch.setattr(webhook.whatsapp_service, "send_message", fake_send)

    webhook.process_audio_message("155501234567", "media-123")

    assert "type your question" in sent["text"].lower()


def test_process_audio_treats_control_only_transcript_as_empty(monkeypatch):
    sent = {}
    answered = []

    monkeypatch.setattr(
        webhook.whatsapp_service, "download_media", lambda _id: (b"audio", "audio/ogg")
    )
    monkeypatch.setattr(
        webhook.voice_service, "transcribe", lambda *a, **k: " \x00\x01\n\t "
    )
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_message",
        lambda _to, text: sent.update(text=text),
    )
    monkeypatch.setattr(
        webhook,
        "_answer_and_persist",
        lambda *a, **k: answered.append(a),
    )

    webhook.process_audio_message("155501234567", "media-123")

    assert "type your question" in sent["text"].lower()
    assert answered == []


def test_process_audio_replies_with_voice_and_text(monkeypatch):
    sent = {"text": None, "audio": None}
    answered = {}

    def fake_quick_reply(phone_number, message_text):
        answered["text"] = message_text
        return "Here are the fees.", None, "rag"

    def fake_record(phone_number, message_text, reply, intent_type, routing, input_type="text"):
        answered["input_type"] = input_type

    monkeypatch.setattr(webhook.chat_store, "quick_reply", fake_quick_reply)
    monkeypatch.setattr(webhook.chat_store, "record_exchange", fake_record)
    monkeypatch.setattr(
        webhook.whatsapp_service, "download_media", lambda _id: (b"audio", "audio/ogg")
    )
    monkeypatch.setattr(webhook.voice_service, "transcribe", lambda *a, **k: "How much are fees?")
    monkeypatch.setattr(webhook.voice_service, "synthesize", lambda _text: b"mp3-bytes")
    monkeypatch.setattr(webhook.whatsapp_service, "upload_media", lambda *a, **k: "out-media-1")

    def fake_send(to_number, text):
        sent["text"] = text

    def fake_send_audio(to_number, media_id):
        sent["audio"] = media_id

    monkeypatch.setattr(webhook.whatsapp_service, "send_message", fake_send)
    monkeypatch.setattr(webhook.whatsapp_service, "send_audio", fake_send_audio)

    webhook.process_audio_message("155501234567", "media-123")

    assert answered["text"] == "How much are fees?"
    assert answered["input_type"] == "audio"
    assert sent["text"] == "Here are the fees."
    assert sent["audio"] == "out-media-1"


def test_process_audio_does_not_read_generic_fallback_aloud(monkeypatch):
    sent = {"audio": None, "text": None}

    def fake_quick_reply(phone_number, message_text):
        return webhook.reply_engine.FALLBACK_TEXT, None, "rag"

    monkeypatch.setattr(webhook.chat_store, "quick_reply", fake_quick_reply)
    monkeypatch.setattr(webhook.chat_store, "record_exchange", lambda *a, **k: None)
    monkeypatch.setattr(
        webhook.whatsapp_service, "download_media", lambda _id: (b"audio", "audio/ogg")
    )
    monkeypatch.setattr(webhook.voice_service, "transcribe", lambda *a, **k: "wetin yu sabi")
    monkeypatch.setattr(
        webhook.voice_service,
        "synthesize",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("TTS should not run")),
    )
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_message",
        lambda to_number, text: sent.update(text=text),
    )
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_audio",
        lambda to_number, media_id: sent.update(audio=media_id),
    )

    webhook.process_audio_message("155501234567", "media-123")

    assert webhook.reply_engine.is_generic_fallback(sent["text"])
    assert sent["audio"] is None


def test_process_audio_skips_voice_reply_when_disabled(monkeypatch):
    sent = {"audio": None}

    def fake_quick_reply(phone_number, message_text):
        return "Text only reply.", None, "rag"

    monkeypatch.setattr(webhook.chat_store, "quick_reply", fake_quick_reply)
    monkeypatch.setattr(webhook.chat_store, "record_exchange", lambda *a, **k: None)
    monkeypatch.setattr(webhook.settings, "VOICE_REPLIES_ENABLED", False)
    monkeypatch.setattr(
        webhook.whatsapp_service, "download_media", lambda _id: (b"audio", "audio/ogg")
    )
    monkeypatch.setattr(webhook.voice_service, "transcribe", lambda *a, **k: "Hi")
    monkeypatch.setattr(webhook.whatsapp_service, "send_message", lambda *a, **k: None)
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_audio",
        lambda to_number, media_id: sent.update(audio=media_id),
    )

    webhook.process_audio_message("155501234567", "media-123")

    assert sent["audio"] is None


def test_process_audio_skips_voice_for_exam_schedule(monkeypatch):
    sent = {"text": None, "audio": None}
    synth = {"called": False}

    def fake_quick_reply(phone_number, message_text):
        return "Exam timetable\n\nROW 1", "exam_schedule", "exam"

    def fake_synth(_text):
        synth["called"] = True
        return b"mp3-bytes"

    monkeypatch.setattr(webhook.chat_store, "quick_reply", fake_quick_reply)
    monkeypatch.setattr(webhook.chat_store, "record_exchange", lambda *a, **k: None)
    monkeypatch.setattr(
        webhook.whatsapp_service, "download_media", lambda _id: (b"audio", "audio/ogg")
    )
    monkeypatch.setattr(webhook.voice_service, "transcribe", lambda *a, **k: "my exam schedule")
    monkeypatch.setattr(webhook.voice_service, "synthesize", fake_synth)
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_message",
        lambda _to, text: sent.update(text=text),
    )
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_audio",
        lambda _to, media_id: sent.update(audio=media_id),
    )

    webhook.process_audio_message("155501234567", "media-123")

    assert sent["text"] == "Exam timetable\n\nROW 1"
    assert synth["called"] is False
    assert sent["audio"] is None


def test_process_audio_skips_voice_for_long_text(monkeypatch):
    sent = {"audio": None}
    synth = {"called": False}

    def fake_quick_reply(phone_number, message_text):
        return "x" * 801, None, "rag"

    def fake_synth(_text):
        synth["called"] = True
        return b"mp3-bytes"

    monkeypatch.setattr(webhook.chat_store, "quick_reply", fake_quick_reply)
    monkeypatch.setattr(webhook.chat_store, "record_exchange", lambda *a, **k: None)
    monkeypatch.setattr(
        webhook.whatsapp_service, "download_media", lambda _id: (b"audio", "audio/ogg")
    )
    monkeypatch.setattr(webhook.voice_service, "transcribe", lambda *a, **k: "Hi")
    monkeypatch.setattr(webhook.voice_service, "synthesize", fake_synth)
    monkeypatch.setattr(webhook.whatsapp_service, "send_message", lambda *a, **k: None)
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "send_audio",
        lambda _to, media_id: sent.update(audio=media_id),
    )

    webhook.process_audio_message("155501234567", "media-123")

    assert synth["called"] is False
    assert sent["audio"] is None


def _sign(body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def test_webhook_rejects_missing_signature_when_secret_set(monkeypatch):
    def fake_process_message(from_number, message_text):
        raise AssertionError("process_message should not be called")

    monkeypatch.setenv("WHATSAPP_APP_SECRET", "test-app-secret")
    monkeypatch.setattr(webhook, "process_message", fake_process_message)
    body = json.dumps(MESSAGE_PAYLOAD).encode()
    with TestClient(app) as client:
        response = client.post(
            "/webhook/whatsapp", content=body, headers={"Content-Type": "application/json"}
        )
    assert response.status_code == 403


def test_webhook_rejects_invalid_signature(monkeypatch):
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "test-app-secret")
    monkeypatch.setattr(webhook, "process_message", lambda *a: None)
    body = json.dumps(MESSAGE_PAYLOAD).encode()
    with TestClient(app) as client:
        response = client.post(
            "/webhook/whatsapp",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": "sha256=deadbeef",
            },
        )
    assert response.status_code == 403


def test_webhook_accepts_valid_signature(monkeypatch):
    captured = {}

    def fake_process_message(from_number, message_text):
        captured["text"] = message_text

    monkeypatch.setenv("WHATSAPP_APP_SECRET", "test-app-secret")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setattr(webhook, "process_message", fake_process_message)
    body = json.dumps(MESSAGE_PAYLOAD).encode()
    with TestClient(app) as client:
        response = client.post(
            "/webhook/whatsapp",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign(body, "test-app-secret"),
            },
        )
    assert response.status_code == 200
    assert captured["text"] == "What programmes do you offer?"


def test_webhook_sends_typing_indicator_for_text(monkeypatch):
    typing = []
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setattr(webhook, "process_message", lambda *a: None)
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "mark_read_with_typing",
        lambda message_id: typing.append(message_id),
    )
    with TestClient(app) as client:
        response = client.post("/webhook/whatsapp", json=MESSAGE_PAYLOAD)
    assert response.status_code == 200
    assert typing == ["wamid.HBgLPTAwMTcwMzEwNTUyNVUR"]


def test_webhook_sends_typing_indicator_for_audio(monkeypatch):
    typing = []
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setattr(webhook, "process_audio_message", lambda *a: None)
    monkeypatch.setattr(
        webhook.whatsapp_service,
        "mark_read_with_typing",
        lambda message_id: typing.append(message_id),
    )
    with TestClient(app) as client:
        response = client.post("/webhook/whatsapp", json=AUDIO_PAYLOAD)
    assert response.status_code == 200
    assert typing == ["wamid.audio.1"]


def test_mark_read_with_typing_posts_expected_payload(monkeypatch):
    from app.services import whatsapp_service

    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "token-abc")
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"success": True}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def post(self, url, headers=None, json=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            return FakeResponse()

    monkeypatch.setattr(whatsapp_service.httpx, "Client", FakeClient)

    result = whatsapp_service.mark_read_with_typing("wamid.test")

    assert result == {"success": True}
    assert captured["url"].endswith("/123456789012345/messages")
    assert captured["json"] == {
        "messaging_product": "whatsapp",
        "status": "read",
        "message_id": "wamid.test",
        "typing_indicator": {"type": "text"},
    }


def test_mark_read_with_typing_skips_without_credentials(monkeypatch):
    from app.services import whatsapp_service

    monkeypatch.delenv("WHATSAPP_PHONE_NUMBER_ID", raising=False)
    monkeypatch.delenv("WHATSAPP_ACCESS_TOKEN", raising=False)

    assert whatsapp_service.mark_read_with_typing("wamid.test") is None


def test_process_text_skips_when_reply_already_sent(monkeypatch):
    called = []
    monkeypatch.setattr(webhook.dedupe, "claim_outbound", lambda *a, **k: False)
    monkeypatch.setattr(webhook, "process_message", lambda *a: called.append(a))

    webhook._process_text("155501234567", "Hi", "wamid.x")

    assert called == []


def test_process_text_replies_when_claim_granted(monkeypatch):
    called = []
    monkeypatch.setattr(webhook.dedupe, "claim_outbound", lambda *a, **k: True)
    monkeypatch.setattr(webhook, "process_message", lambda *a: called.append(a))

    webhook._process_text("155501234567", "Hi", "wamid.x")

    assert len(called) == 1


def test_as_text_unwraps_a_leaked_tuple():
    from app.services import whatsapp_service

    leaked = ("You are in BICT.", "class_lookup", "class")
    assert whatsapp_service._as_text(leaked) == "You are in BICT."
    assert whatsapp_service._as_text(None) == ""


def test_answer_and_persist_unwraps_a_tuple_reply(monkeypatch):
    sent = []
    leaked = (("You are in BICT.", "class_lookup", "class"), "class_lookup", "class")
    monkeypatch.setattr(webhook.chat_store, "quick_reply", lambda *a, **k: leaked)
    monkeypatch.setattr(webhook.chat_store, "record_exchange", lambda *a, **k: None)

    def fake_send(to, text):
        sent.append(text)

    monkeypatch.setattr(webhook.whatsapp_service, "send_message", fake_send)
    monkeypatch.setattr(webhook.support_service, "bot_is_paused", lambda *a, **k: False)

    webhook._answer_and_persist("155501234567", "what class am i in")

    assert sent == ["You are in BICT."]


def test_unsupported_message_reply_is_sent_only_once_per_message_id(monkeypatch):
    calls = []
    monkeypatch.setattr(
        webhook,
        "process_unsupported_message",
        lambda from_number, message_type: calls.append((from_number, message_type)),
    )

    webhook._process_unsupported("155501234567", "image", "wamid.dedupe.unsupported")
    webhook._process_unsupported("155501234567", "image", "wamid.dedupe.unsupported")

    assert calls == [("155501234567", "image")]


def test_verify_rejects_empty_token_when_configured(monkeypatch):
    monkeypatch.setenv("WEBHOOK_VERIFY_TOKEN", "test_verify_token")
    with TestClient(app) as client:
        response = client.get(
            "/webhook/whatsapp",
            params={"hub.mode": "subscribe", "hub.challenge": "12345"},
        )
    assert response.status_code == 403


def test_webhook_strips_control_bytes_from_inbound_text(monkeypatch):
    captured = {}

    def fake_process_message(from_number, message_text):
        captured["text"] = message_text

    payload = json.loads(json.dumps(MESSAGE_PAYLOAD))
    payload["entry"][0]["changes"][0]["value"]["messages"][0]["text"]["body"] = (
        "Fees\x00?\x01"
    )
    payload["entry"][0]["changes"][0]["value"]["messages"][0]["id"] = (
        "wamid.control-bytes"
    )

    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "123456789012345")
    monkeypatch.setattr(webhook, "process_message", fake_process_message)
    with TestClient(app) as client:
        response = client.post("/webhook/whatsapp", json=payload)

    assert response.status_code == 200
    assert captured["text"] == "Fees?"
