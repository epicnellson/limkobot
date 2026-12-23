import logging

import pytest

from app.services import whatsapp_service

PHONE_NUMBER = "155501234567"
ACCESS_TOKEN = "test-secret-token"
PRIVATE_REPLY = "private reply body"
ERROR_CODE = 131030
ERROR_MESSAGE = "Recipient phone number not in allowed list"


class _ErrorResponse:
    def __init__(self, message=ERROR_MESSAGE):
        self.status_code = 400
        self._message = message

    def json(self):
        return {
            "error": {
                "message": self._message,
                "type": "OAuthException",
                "code": ERROR_CODE,
            }
        }

    def raise_for_status(self):
        raise AssertionError("structured status handling should run first")


def _install_fake_client(monkeypatch, response=None):
    response = response or _ErrorResponse()

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None, data=None, files=None):
            return response

    monkeypatch.setattr(
        whatsapp_service, "_credentials", lambda: ("phone-id", ACCESS_TOKEN)
    )
    monkeypatch.setattr(whatsapp_service.httpx, "Client", _FakeClient)


@pytest.mark.parametrize(
    "action,call,raises",
    [
        (
            "send_message",
            lambda number: whatsapp_service.send_message(number, PRIVATE_REPLY),
            True,
        ),
        (
            "send_buttons",
            lambda number: whatsapp_service.send_buttons(
                number, "Choose a topic", [("fees", "Fees")]
            ),
            True,
        ),
        (
            "send_image",
            lambda number: whatsapp_service.send_image(number, "media-1"),
            True,
        ),
        (
            "send_document",
            lambda number: whatsapp_service.send_document(
                number, "media-1", filename="fees.pdf"
            ),
            True,
        ),
        (
            "send_list",
            lambda number: whatsapp_service.send_list(
                number,
                "Choose a topic",
                "Options",
                [{"title": "Topics", "rows": [{"id": "fees", "title": "Fees"}]}],
            ),
            False,
        ),
        (
            "send_reaction",
            lambda number: whatsapp_service.send_reaction(number, "wamid-1"),
            False,
        ),
        (
            "send_audio",
            lambda number: whatsapp_service.send_audio(number, "media-1"),
            False,
        ),
        (
            "send_template",
            lambda number: whatsapp_service.send_template(number, "hello_world"),
            True,
        ),
        (
            "upload_media",
            lambda _number: whatsapp_service.upload_media(b"audio-bytes"),
            False,
        ),
        (
            "mark_read_with_typing",
            lambda _number: whatsapp_service.mark_read_with_typing("wamid-1"),
            False,
        ),
    ],
)
def test_graph_error_logs_status_code_and_message_without_private_data(
    monkeypatch, caplog, action, call, raises
):
    _install_fake_client(monkeypatch)
    caplog.clear()

    with caplog.at_level(logging.ERROR, logger=whatsapp_service.__name__):
        if raises:
            with pytest.raises(whatsapp_service.WhatsAppAPIError) as excinfo:
                call(PHONE_NUMBER)
            assert str(excinfo.value) == f"{ERROR_CODE}: {ERROR_MESSAGE}"
        else:
            assert call(PHONE_NUMBER) is None

    records = [
        record
        for record in caplog.records
        if record.name == whatsapp_service.__name__
    ]
    log_text = "\n".join(record.getMessage() for record in records)
    assert f"WhatsApp {action} failed: HTTP 400" in log_text
    assert str(ERROR_CODE) in log_text
    assert ERROR_MESSAGE in log_text
    assert PHONE_NUMBER not in caplog.text
    assert ACCESS_TOKEN not in caplog.text
    assert PRIVATE_REPLY not in caplog.text


def test_graph_error_redacts_phone_and_token_echoed_in_body(monkeypatch, caplog):
    body_message = f"recipient {PHONE_NUMBER} token {ACCESS_TOKEN} rejected"
    _install_fake_client(monkeypatch, _ErrorResponse(body_message))
    caplog.clear()

    with caplog.at_level(logging.ERROR, logger=whatsapp_service.__name__):
        with pytest.raises(whatsapp_service.WhatsAppAPIError) as excinfo:
            whatsapp_service.send_message(PHONE_NUMBER, PRIVATE_REPLY)

    assert PHONE_NUMBER not in str(excinfo.value)
    assert ACCESS_TOKEN not in str(excinfo.value)
    assert PHONE_NUMBER not in caplog.text
    assert ACCESS_TOKEN not in caplog.text
    assert str(ERROR_CODE) in str(excinfo.value)
    assert "rejected" in str(excinfo.value)

