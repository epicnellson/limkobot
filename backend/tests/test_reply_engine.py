import pytest

from app.services import reply_engine


def test_menu_digit_returns_menu_routing(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)

    reply, intent, routing = reply_engine.select_reply("1")

    assert routing == "menu"
    assert intent == "fees"
    assert "couldn't find" in reply
    assert "reply YES" in reply


def test_menu_fees_prefers_knowledge_base(monkeypatch):
    monkeypatch.setattr(
        reply_engine, "rag_try_answer", lambda _query: "Tuition is NLE 5,760 per semester."
    )

    reply, intent, routing = reply_engine.select_reply("1")

    assert routing == "menu"
    assert intent == "fees"
    assert "5,760" in reply


def test_fee_question_prefers_knowledge_base(monkeypatch):
    monkeypatch.setattr(
        reply_engine, "rag_try_answer", lambda _query: "Fees: NLE 5,760 per semester."
    )

    reply, intent, routing = reply_engine.select_reply("How much are the fees?")

    assert routing == "rule"
    assert intent == "fees"
    assert "5,760" in reply


def test_rule_keyword_returns_rule_routing(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)

    reply, intent, routing = reply_engine.select_reply("What programmes do you offer?")

    assert routing == "rule"
    assert intent == "programmes"
    assert "couldn't find" in reply
    assert "reply YES" in reply


def test_menu_fees_without_kb_hit_has_no_hardcoded_fee(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)

    reply, intent, routing = reply_engine.select_reply("1")

    assert routing == "menu"
    assert intent == "fees"
    assert "couldn't find" in reply
    assert "NLE" not in reply
    assert "USD 100" not in reply


def test_programmes_answer_comes_from_knowledge_base(monkeypatch):
    monkeypatch.setattr(
        reply_engine,
        "rag_try_answer",
        lambda _query: "Programmes include Diploma in Information Technology.",
    )

    reply, intent, _ = reply_engine.select_reply("What programmes do you offer?")

    assert intent == "programmes"
    assert "Diploma in Information Technology" in reply


def test_krio_question_prefers_knowledge_base(monkeypatch):
    monkeypatch.setattr(
        reply_engine, "rag_try_answer", lambda _query: "Di application fee na NLE 250."
    )

    reply, intent, routing = reply_engine.select_reply("Aw much di fees naw?")

    assert routing == "rag"
    assert intent is None
    assert "NLE 250" in reply


def test_krio_message_does_not_call_rag_and_llm_twice(monkeypatch):
    rag_calls = []
    llm_calls = []

    def fake_rag(query, student=None):
        rag_calls.append(query)
        return None

    def fake_llm(text, **kwargs):
        llm_calls.append(text)
        return None

    monkeypatch.setattr(reply_engine, "rag_try_answer", fake_rag)
    monkeypatch.setattr(reply_engine, "llm_answer", fake_llm)

    reply, _intent, routing = reply_engine.select_reply("wetin yu sabi")

    assert reply == reply_engine.FALLBACK_TEXT
    assert routing == "rag"
    assert len(rag_calls) == 1
    assert len(llm_calls) == 1


def test_unknown_message_falls_back_to_rag():
    reply, intent, routing = reply_engine.select_reply("tell me a joke")

    assert routing == "rag"
    assert intent is None
    assert "couldn't find" in reply
    assert "reply YES" in reply


def test_is_negative_matches_complaint_words():
    assert reply_engine.is_negative("I am disappointed with the service") is True
    assert reply_engine.is_negative("Thank you very much") is False


def test_welcome_text_points_to_see_options():
    assert "Welcome to Limkokwing University" in reply_engine.WELCOME_TEXT
    assert "See options" in reply_engine.WELCOME_TEXT
    assert "1. Fees" not in reply_engine.WELCOME_TEXT


def test_repeated_greeting_after_welcome_uses_short_welcome_back(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)
    monkeypatch.setattr(reply_engine, "llm_answer", lambda _text: None)
    history = (
        "Student: hi\n"
        "LimkoBot: " + " ".join(reply_engine.WELCOME_TEXT.split())
    )

    reply, intent, routing = reply_engine.select_reply(
        "hello", conversation_history=history
    )

    assert intent == "greeting"
    assert routing == "rule"
    assert reply == reply_engine.WELCOME_BACK_TEXT
    assert "Welcome to Limkokwing University" not in reply


def test_first_greeting_still_gets_full_welcome(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)
    monkeypatch.setattr(reply_engine, "llm_answer", lambda _text: None)

    reply, intent, routing = reply_engine.select_reply(
        "hello", conversation_history="Student: what are the fees?"
    )

    assert intent == "greeting"
    assert routing == "rule"
    assert reply == reply_engine.WELCOME_TEXT


def test_menu_word_returns_welcome_text():
    reply, intent, routing = reply_engine.select_reply("MENU")

    assert routing == "menu"
    assert intent == "menu"
    assert reply == reply_engine.WELCOME_TEXT
    assert "See options" in reply
    assert "1. Fees" not in reply


def test_greeting_uses_word_boundaries():
    _, _, routing = reply_engine.select_reply("this is fine")

    assert routing == "rag"


def test_greeting_tolerates_typo(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)
    monkeypatch.setattr(reply_engine, "llm_answer", lambda _text: None)

    reply, intent, routing = reply_engine.select_reply("helo")

    assert intent == "greeting"
    assert routing == "rule"
    assert reply.startswith("Welcome to Limkokwing University")


def test_fee_topic_tolerates_typo(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)

    _, intent, routing = reply_engine.select_reply("tution")

    assert intent == "fees"
    assert routing == "rule"


def test_registration_topic_tolerates_typo(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)

    _, intent, _ = reply_engine.select_reply("registraton")

    assert intent == "registration"


def test_sms_shorthand_is_expanded_for_matching(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: "Fee answer")

    reply, intent, _ = reply_engine.select_reply("hw much are d fees")

    assert intent == "fees"
    assert reply == "Fee answer"


def test_unrelated_short_message_is_not_fuzzy_matched():
    _, _, routing = reply_engine.select_reply("this is fine")

    assert routing == "rag"


def test_out_of_range_menu_number_gets_guidance():
    reply, intent, routing = reply_engine.select_reply("12")

    assert routing == "menu"
    assert intent is None
    assert "See options" in reply


def test_low_information_message_skips_llm(monkeypatch):
    calls = []
    monkeypatch.setattr(
        reply_engine, "llm_answer", lambda text: calls.append(text) or "LLM reply"
    )

    for junk in ("A", "@", "90500)))))"):
        reply, intent, routing = reply_engine.select_reply(junk)
        assert reply == reply_engine.CLARIFY_TEXT
        assert intent is None
        assert routing == "clarify"

    assert calls == []


def test_llm_fallback_used_when_available(monkeypatch):
    monkeypatch.setattr(reply_engine, "llm_answer", lambda _text: "Krio answer")

    reply, intent, routing = reply_engine.select_reply("Aw di tin de go naw?")

    assert reply == "Krio answer"
    assert intent is None
    assert routing == "llm"


def test_krio_greeting_matches_rule():
    _, intent, routing = reply_engine.select_reply("Kushɛ, aw yu du")

    assert routing == "rule"
    assert intent == "greeting"


def test_krio_thanks_matches_rule():
    _, intent, _ = reply_engine.select_reply("Tɛnki papa")

    assert intent == "thanks"


def test_krio_question_falls_back_to_llm_when_rag_empty(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)
    monkeypatch.setattr(reply_engine, "llm_answer", lambda _text: "Krio fee answer")

    reply, intent, routing = reply_engine.select_reply("Aw much di fees naw?")

    assert reply == "Krio fee answer"
    assert intent is None
    assert routing == "llm"


def test_english_fee_question_stays_rule(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)

    _, intent, routing = reply_engine.select_reply("How much are the fees?")

    assert intent == "fees"
    assert routing == "rule"


def test_looks_krio_detection():
    assert reply_engine._looks_krio("Aw yu du, mi want know") is True
    assert reply_engine._looks_krio("How much are the fees?") is False


def test_looks_krio_handles_whisper_spelling_variants():
    assert reply_engine._looks_krio("Mi dey go skul tumara") is True
    assert reply_engine._looks_krio("A gud, tenki ya") is True
    assert reply_engine._looks_krio("A de fine, aw di bodi") is True
    assert reply_engine._looks_krio("Please send the fee structure") is False


def test_is_krio_detects_capitalized_greeting():
    assert reply_engine._is_krio("Tenki ya") is True
    assert reply_engine._is_krio("How di body?") is True


def test_krio_greeting_gets_krio_welcome():
    reply, intent, routing = reply_engine.select_reply("Kushɛ")

    assert intent == "greeting"
    assert routing == "rule"
    assert "Wɛlkɔm" in reply


def test_plural_krio_greeting_matches_rule(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)
    monkeypatch.setattr(reply_engine, "llm_answer", lambda _text: None)

    reply, intent, routing = reply_engine.select_reply("Aw una de")

    assert intent == "greeting"
    assert routing == "rule"
    assert "Wɛlkɔm" in reply


def test_english_greeting_gets_english_welcome():
    reply, intent, _ = reply_engine.select_reply("Hello")

    assert intent == "greeting"
    assert reply.startswith("Welcome to Limkokwing University")


def test_ad_prefill_counts_as_greeting():
    reply, intent, routing = reply_engine.select_reply(
        "Hello! I am interested in learning more about Limkokwing University"
    )

    assert intent == "greeting"
    assert routing == "rule"
    assert "See options" in reply


def test_menu_registration_uses_portal_fallback_without_kb(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)

    reply, intent, routing = reply_engine.select_reply("3")

    assert intent == "registration"
    assert routing == "menu"
    assert "student portal" in reply.lower()
    assert "still learning" not in reply.lower()


def test_affirmative_continues_last_topic(monkeypatch):
    monkeypatch.setattr(
        reply_engine, "rag_try_answer", lambda _query: "Fees: NLE 5,760 per semester."
    )

    reply, intent, routing = reply_engine.select_reply("yes", last_intent="fees")

    assert routing == "followup"
    assert intent == "fees"
    assert "5,760" in reply


def test_affirmative_followup_without_kb_hit_has_no_hardcoded_topic(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)

    reply, intent, routing = reply_engine.select_reply("ok please", last_intent="programmes")

    assert routing == "followup"
    assert intent == "programmes"
    assert "couldn't find" in reply


@pytest.mark.parametrize("text", ["the others", "the rest", "more", "others please"])
def test_continue_phrase_repeats_last_topic(monkeypatch, text):
    seen = []
    monkeypatch.setattr(
        reply_engine,
        "rag_try_answer",
        lambda query: seen.append(query) or "Admission steps from the knowledge base.",
    )

    reply, intent, routing = reply_engine.select_reply(text, last_intent="admissions")

    assert routing == "followup"
    assert intent == "admissions"
    assert reply == "Admission steps from the knowledge base."
    assert seen


@pytest.mark.parametrize(
    "text",
    ["any other programmes", "what other programmes", "others", "the rest", "more"],
)
def test_more_programmes_after_listing_does_not_repeat_list(monkeypatch, text):
    seen = []
    monkeypatch.setattr(
        reply_engine,
        "rag_try_answer",
        lambda query: seen.append(query) or "Full list of programmes.",
    )

    reply, intent, routing = reply_engine.select_reply(text, last_intent="programmes")

    assert routing == "followup"
    assert intent == "programmes"
    assert reply == reply_engine.NO_MORE_PROGRAMMES_TEXT
    assert not seen


def test_negative_acknowledges_last_topic():
    reply, intent, routing = reply_engine.select_reply("no thanks", last_intent="fees")

    assert routing == "followup"
    assert intent is None
    assert "no problem" in reply.lower()


def test_affirmative_with_extra_question_is_not_continuation(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)

    reply, intent, routing = reply_engine.select_reply(
        "yes how much are the fees?", last_intent="programmes"
    )

    assert routing == "rule"
    assert intent == "fees"


# --- Regression: whole-word routing (no substring topic hijacks) ---


def test_coffee_is_not_a_fee_question(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)
    monkeypatch.setattr(reply_engine, "llm_answer", lambda _text: None)

    _, intent, _ = reply_engine.select_reply("I need a coffee")

    assert intent != "fees"


def test_costume_is_not_a_cost_question(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)
    monkeypatch.setattr(reply_engine, "llm_answer", lambda _text: None)

    _, intent, _ = reply_engine.select_reply("I need a costume for the play")

    assert intent != "fees"


def test_badge_is_not_distress():
    assert reply_engine.is_negative("I lost my badge") is False
    assert reply_engine.is_negative("This is a bad service") is True


def test_greeting_with_a_real_topic_answers_the_topic(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: "Fee answer")

    reply, intent, routing = reply_engine.select_reply(
        "Hello, how much are the fees?"
    )

    assert intent == "fees"
    assert routing == "rule"
    assert reply == "Fee answer"


def test_plural_topic_matches_its_rule(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: "Docs")

    _, intent, _ = reply_engine.select_reply("Where are the documents?")

    assert intent == "documents"


def test_a_student_id_is_not_low_information():
    assert reply_engine._is_low_information("905004466") is False


def test_location_reply_grounds_in_campus_details(monkeypatch):
    captured = {}

    def fake_rag(query, **kwargs):
        captured["query"] = query
        return "Freetown Campus is at 51 Regent Road."

    monkeypatch.setattr(reply_engine, "rag_try_answer", fake_rag)

    reply = reply_engine.location_reply()

    assert "51 Regent Road" in reply
    assert "location" in captured["query"]


def test_location_reply_falls_back_when_kb_empty(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)

    assert reply_engine.location_reply() == reply_engine.LOCATION_FALLBACK_TEXT


def test_select_reply_forwards_history_to_rag(monkeypatch):
    calls = {}

    def fake_rag(query, **kwargs):
        calls["history"] = kwargs.get("conversation_history")
        return "History-aware answer"

    monkeypatch.setattr(reply_engine, "rag_try_answer", fake_rag)

    reply, intent, routing = reply_engine.select_reply(
        "How much are the fees?",
        conversation_history="Student: hi\nLimkoBot: hello",
    )

    assert reply == "History-aware answer"
    assert intent == "fees"
    assert routing == "rule"
    assert calls["history"] == "Student: hi\nLimkoBot: hello"


def test_select_reply_forwards_history_to_llm(monkeypatch):
    captured = {}

    def fake_llm(text, conversation_history=None):
        captured["history"] = conversation_history
        return "LLM answer"

    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda *a, **k: None)
    monkeypatch.setattr(reply_engine, "llm_answer", fake_llm)
    monkeypatch.setattr(reply_engine.router_service, "classify", lambda *a, **k: None)

    reply, _, routing = reply_engine.select_reply(
        "what is my assigned group please",
        conversation_history="Student: hi\nLimkoBot: hello",
    )

    assert reply == "LLM answer"
    assert routing == "llm"
    assert captured["history"] == "Student: hi\nLimkoBot: hello"


def test_unsupported_text_mentions_images_and_locations():
    assert "images" in reply_engine.UNSUPPORTED_TEXT
    assert "locations" in reply_engine.UNSUPPORTED_TEXT


@pytest.mark.parametrize(
    "message",
    ["Who are you?", "what can you do", "What is LimkoBot?", "are you human"],
)
def test_identity_questions_answer_without_retrieval(monkeypatch, message):
    def _no_rag(*args, **kwargs):
        raise AssertionError("identity questions must not call RAG")

    monkeypatch.setattr(reply_engine, "rag_try_answer", _no_rag)
    monkeypatch.setattr(reply_engine, "_rag_call", _no_rag)

    reply, intent, routing = reply_engine.select_reply(message)

    assert intent == "identity"
    assert routing == "rule"
    assert reply == reply_engine.IDENTITY_TEXT


def _set_menu_rows(monkeypatch, keys, contents=None):
    from app.services import menu_service

    rows = {}
    order = 0
    for base in menu_service.DEFAULT_ITEMS:
        enabled = base["key"] in keys
        if enabled:
            order += 1
        rows[base["key"]] = {
            "title": base["title"],
            "description": "",
            "content": (contents or {}).get(base["key"], ""),
            "sort_order": order if enabled else base["sort_order"],
            "enabled": enabled,
        }
    monkeypatch.setattr(menu_service, "_load_db_rows", lambda: rows)
    menu_service.invalidate_cache()


def test_default_menu_hints_point_to_see_options():
    assert "See options" in reply_engine.CLARIFY_TEXT
    assert "See options" in reply_engine.WELCOME_BACK_TEXT
    assert "1 to 9" not in reply_engine.CLARIFY_TEXT

    reply, _, _ = reply_engine.select_reply("??")
    assert reply == reply_engine.CLARIFY_TEXT
    assert "See options" in reply

    reply, _, _ = reply_engine.select_reply(
        "hi", conversation_history="LimkoBot: Welcome to Limkokwing University"
    )
    assert reply == reply_engine.WELCOME_BACK_TEXT
    assert "See options" in reply


def test_menu_hints_point_to_see_options_regardless_of_enabled_items(monkeypatch):
    from app.services import menu_service

    _set_menu_rows(monkeypatch, ["fees", "support"])
    try:
        reply, _, _ = reply_engine.select_reply("??")
        assert "See options" in reply
        assert "1 to 2" not in reply

        reply, _, _ = reply_engine.select_reply("12")
        assert "See options" in reply
        assert "1 to 2" not in reply

        reply, _, _ = reply_engine.select_reply(
            "hi", conversation_history="LimkoBot: Welcome to Limkokwing University"
        )
        assert "See options" in reply

        reply, _, _ = reply_engine.select_reply(
            "kushɛ", conversation_history="LimkoBot: Wɛlkɔm na Limkokwing University"
        )
        assert "See options" in reply

        support_hint = "tap *See options* below and choose Support"
        assert support_hint in reply_engine.distress_text()
        assert support_hint in reply_engine.location_fallback_text()
        monkeypatch.setattr(reply_engine, "_rag_call", lambda *args, **kwargs: None)
        assert support_hint in reply_engine.location_reply()

        welcome = reply_engine.welcome_text()
        assert "See options" in welcome
        assert "1. Fees" not in welcome
        assert "2. Support" not in welcome
    finally:
        menu_service.invalidate_cache()


def test_configured_menu_content_never_calls_rag_or_llm(monkeypatch):
    from app.services import menu_service

    contents = {
        "fees": "Tuition is NLE 5,760 per semester.",
        "registration": "Registration opens on 1 March at the student portal.",
    }
    _set_menu_rows(
        monkeypatch,
        [base["key"] for base in menu_service.DEFAULT_ITEMS],
        contents,
    )

    def _forbidden(*args, **kwargs):
        raise AssertionError("configured menu content must be used verbatim")

    monkeypatch.setattr(reply_engine, "_rag_call", _forbidden)
    monkeypatch.setattr(reply_engine, "rag_try_answer", _forbidden)
    monkeypatch.setattr(reply_engine, "llm_answer", _forbidden)
    monkeypatch.setattr(reply_engine, "_ask_llm", _forbidden)
    try:
        expected_fees = contents["fees"] + "\n\n" + reply_engine.FLOW_END_TEXT
        reply, intent, routing = reply_engine.select_reply("1")
        assert (reply, intent, routing) == (expected_fees, "fees", "menu")

        reply, intent, routing = reply_engine.select_reply("how much are the fees?")
        assert (reply, intent, routing) == (expected_fees, "fees", "rule")

        expected_registration = (
            contents["registration"] + "\n\n" + reply_engine.FLOW_END_TEXT
        )
        tapped = reply_engine.select_reply("3")
        typed = reply_engine.select_reply("how do I register?")
        assert tapped == (expected_registration, "registration", "menu")
        assert typed == (expected_registration, "registration", "rule")
    finally:
        menu_service.invalidate_cache()


def test_empty_menu_content_keeps_rag_and_shared_fallback(monkeypatch):
    from app.services import menu_service

    _set_menu_rows(
        monkeypatch,
        [base["key"] for base in menu_service.DEFAULT_ITEMS],
        {},
    )
    calls = []
    monkeypatch.setattr(
        reply_engine,
        "_rag_call",
        lambda query, *args, **kwargs: calls.append(query) or "RAG answer",
    )
    try:
        tapped, tapped_intent, tapped_routing = reply_engine.select_reply("3")
        typed, typed_intent, typed_routing = reply_engine.select_reply(
            "how do I register?"
        )
        assert tapped == typed == "RAG answer"
        assert tapped_intent == typed_intent == "registration"
        assert tapped_routing == "menu"
        assert typed_routing == "rule"
        assert calls

        monkeypatch.setattr(reply_engine, "_rag_call", lambda *a, **k: None)
        tapped = reply_engine.select_reply("3")
        typed = reply_engine.select_reply("how do I register?")
        assert tapped[0] == typed[0] == reply_engine.MENU_FALLBACKS["registration"]
    finally:
        menu_service.invalidate_cache()
