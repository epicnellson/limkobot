"""Phase 2B menu rules: the menu is shown only on first contact, on a menu
keyword, or after an expired session, and flow endings point to the menu
instead of repeating it."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services import chat_store, onboarding, reply_engine, state_store


@pytest.mark.parametrize(
    "text",
    [
        "menu",
        "MENU",
        "main menu",
        "show menu",
        "back to menu",
        "start",
        "home",
        "back",
        "options",
        "help",
        "0",
        "Menu!",
        "meni",
        "optins",
        "optons",
        "hlep",
        "starts",
    ],
)
def test_menu_keywords_and_typos_show_menu(text):
    assert reply_engine.is_menu_request(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "hi",
        "hello",
        "helo",
        "what are the fees?",
        "I need help with fees",
        "smart",
        "menu please",
        "",
    ],
)
def test_normal_messages_are_not_menu_requests(text):
    assert reply_engine.is_menu_request(text) is False


def test_greeting_hides_menu_when_session_is_active(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda *a, **k: None)

    reply, intent, routing = reply_engine.select_reply("hi", show_menu=False)

    assert (intent, routing) == ("greeting", "rule")
    assert reply == reply_engine.WELCOME_BACK_TEXT
    assert "Reply a number:" not in reply


def test_krio_greeting_hides_menu_when_session_is_active():
    reply, intent, routing = reply_engine.select_reply(
        "aw yu de", show_menu=False
    )

    assert (intent, routing) == ("greeting", "rule")
    assert reply == reply_engine.KRIO_WELCOME_BACK_TEXT
    assert "1. Fees" not in reply


def test_menu_keyword_still_shows_full_menu(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda *a, **k: None)

    reply, intent, routing = reply_engine.select_reply("menu", show_menu=False)

    assert (intent, routing) == ("menu", "menu")
    assert reply == reply_engine.WELCOME_TEXT
    assert "See options" in reply
    assert "1. Fees" not in reply


@pytest.mark.parametrize("message", ["thanks", "thank you"])
def test_thanks_ends_flow_without_menu(message):
    reply, intent, _ = reply_engine.select_reply(message)

    assert intent == "thanks"
    assert reply_engine.FLOW_END_TEXT in reply
    assert "Reply a number:" not in reply


def test_fallback_text_points_to_menu_without_listing_it():
    assert reply_engine.FLOW_END_TEXT in reply_engine.FALLBACK_TEXT
    assert "Reply a number:" not in reply_engine.FALLBACK_TEXT


def test_state_for_turn_finishes_onboarding_into_free_chat():
    done = SimpleNamespace(onboarding_state=onboarding.COMPLETE, pending_intent=None)
    assert (
        state_store.state_for_turn(("done", "onboarding", "onboarding"), done)
        == state_store.FREE_CHAT
    )

    skipped = SimpleNamespace(onboarding_state=onboarding.SKIPPED, pending_intent=None)
    assert (
        state_store.state_for_turn(("skipped", "onboarding", "onboarding"), skipped)
        == state_store.FREE_CHAT
    )

    waiting = SimpleNamespace(onboarding_state=onboarding.ID_ONLY, pending_intent=None)
    assert (
        state_store.state_for_turn(("need id", "onboarding", "onboarding"), waiting)
        == state_store.IN_FLOW
    )


def test_onboarding_completion_ends_without_menu():
    student = SimpleNamespace(
        onboarding_state=None,
        full_name="WhatsApp 23225000000",
        id_number=None,
        programme=None,
        phone_number="23225000000",
        registered_phone="23225000000",
        wa_id=None,
        otp_verified=False,
    )

    reply, intent, routing = onboarding.step(student, "John Bangura 905004466")

    assert reply_engine.FLOW_END_TEXT in reply
    assert "Reply a number:" not in reply
    assert state_store.state_for_turn((reply, intent, routing), student) == (
        state_store.FREE_CHAT
    )


def test_quick_reply_shows_menu_once_then_free_chat(monkeypatch):
    monkeypatch.setattr(chat_store, "SessionLocal", None)
    phone = "232760000010"

    first, _, _ = chat_store.quick_reply(phone, "Hi")
    assert "See options" in first
    assert "Reply a number:" not in first
    assert state_store.get(phone).state == state_store.MENU_SHOWN

    second, intent, routing = chat_store.quick_reply(phone, "Hi")
    assert (intent, routing) == ("greeting", "rule")
    assert second == reply_engine.WELCOME_BACK_TEXT
    assert "Reply a number:" not in second
    assert state_store.get(phone).state == state_store.FREE_CHAT

    menu, intent, routing = chat_store.quick_reply(phone, "menu")
    assert (intent, routing) == ("menu", "menu")
    assert menu == reply_engine.WELCOME_TEXT
    assert state_store.get(phone).state == state_store.MENU_SHOWN


def test_expired_session_greeting_shows_menu_again(monkeypatch):
    monkeypatch.setattr(chat_store, "SessionLocal", None)
    phone = "232760000011"

    chat_store.quick_reply(phone, "Hi")
    row = state_store._memory._rows[phone]
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    reply, _, _ = chat_store.quick_reply(phone, "hello")

    assert reply == reply_engine.WELCOME_TEXT
    assert state_store.get(phone).state == state_store.MENU_SHOWN


def test_thanks_leads_to_free_chat(monkeypatch):
    monkeypatch.setattr(chat_store, "SessionLocal", None)
    phone = "232760000012"

    reply, intent, _ = chat_store.quick_reply(phone, "thanks")

    assert intent == "thanks"
    assert reply_engine.FLOW_END_TEXT in reply
    assert "Reply a number:" not in reply
    assert state_store.get(phone).state == state_store.FREE_CHAT


def test_awaiting_verification_is_not_downgraded_to_free_chat(monkeypatch):
    monkeypatch.setattr(chat_store, "SessionLocal", None)
    phone = "232760000013"
    state_store.transition(phone, state_store.AWAITING_VERIFICATION)

    chat_store.quick_reply(phone, "thanks")

    assert state_store.get(phone).state == state_store.AWAITING_VERIFICATION
