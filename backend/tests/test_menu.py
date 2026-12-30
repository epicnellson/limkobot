from fastapi.testclient import TestClient

from app.services import memory_store
from main import app

client = TestClient(app)


PHONE = "+260760333333"


def setup_function(_):
    memory_store.reset()
    memory_store.register_phone(PHONE)


def _headers() -> dict:
    client.post("/auth/otp/request", json={"phone_number": PHONE})
    code = memory_store.get_active_otp(PHONE)["code"]
    verified = client.post(
        "/auth/otp/verify", json={"phone_number": PHONE, "code": code}
    )
    return {"Authorization": f"Bearer {verified.json()['token']}"}


def _ask(text):
    return client.post(
        "/chat/ask",
        json={"phone_number": PHONE, "message_text": text},
        headers=_headers(),
    ).json()


def test_menu_fees():
    payload = _ask("1")
    assert payload["routing"] == "menu"
    assert payload["bot_message"]["intent_type"] == "fees"
    assert "Anything else" in payload["bot_message"]["message_text"]


def test_menu_exam_schedule():
    payload = _ask("2")
    assert payload["routing"] == "menu"
    assert payload["bot_message"]["intent_type"] == "exam_schedule"


def test_menu_registration():
    payload = _ask("3")
    assert payload["routing"] == "menu"
    assert payload["bot_message"]["intent_type"] == "registration"


def test_menu_faculty():
    payload = _ask("4")
    assert payload["routing"] == "menu"
    assert payload["bot_message"]["intent_type"] == "faculty"


def test_menu_help():
    payload = _ask("5")
    assert payload["routing"] == "menu"
    assert payload["bot_message"]["intent_type"] == "help"


def test_menu_digits_outside_menu_get_guidance():
    payload = _ask("12")
    assert payload["routing"] == "menu"
    assert payload["bot_message"]["intent_type"] is None
    assert "See options" in payload["bot_message"]["message_text"]


def test_menu_still_runs_rule_keywords():
    payload = _ask("hello")
    assert payload["routing"] == "rule"
    assert payload["bot_message"]["intent_type"] == "greeting"
