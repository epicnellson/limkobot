from app.services import reply_engine


def test_menu_digit_returns_menu_routing(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)

    reply, intent, routing = reply_engine.select_reply("1")

    assert routing == "menu"
    assert intent == "fees"
    assert "Fees (2026)" in reply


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
    assert "Information Technology" in reply
    assert "Diploma programmes" in reply


def test_menu_fees_canned_reply_uses_correct_application_fee(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)

    reply, intent, routing = reply_engine.select_reply("1")

    assert routing == "menu"
    assert intent == "fees"
    assert "NLE 250" in reply
    assert "USD 100" not in reply
    assert "11,520" in reply
    assert "9,600" in reply


def test_programmes_canned_reply_lists_all_levels(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)

    reply, _, _ = reply_engine.select_reply("What programmes do you offer?")

    assert "Certificate in Information Technology" in reply
    assert "Business Administration" in reply
    assert "Software Engineering with Multimedia" in reply
    assert "Diploma programmes" in reply


def test_krio_question_prefers_knowledge_base(monkeypatch):
    monkeypatch.setattr(
        reply_engine, "rag_try_answer", lambda _query: "Di application fee na NLE 250."
    )

    reply, intent, routing = reply_engine.select_reply("Aw much di fees naw?")

    assert routing == "rag"
    assert intent is None
    assert "NLE 250" in reply


def test_unknown_message_falls_back_to_rag():
    reply, intent, routing = reply_engine.select_reply("tell me a joke")

    assert routing == "rag"
    assert intent is None
    assert "still learning" in reply


def test_is_negative_matches_complaint_words():
    assert reply_engine.is_negative("I am disappointed with the service") is True
    assert reply_engine.is_negative("Thank you very much") is False


def test_welcome_text_lists_menu_options():
    assert "Welcome to Limkokwing University" in reply_engine.WELCOME_TEXT
    assert "1. Fees" in reply_engine.WELCOME_TEXT


def test_menu_word_returns_welcome_text():
    reply, intent, routing = reply_engine.select_reply("MENU")

    assert routing == "menu"
    assert intent == "menu"
    assert "1. Fees" in reply


def test_greeting_uses_word_boundaries():
    _, _, routing = reply_engine.select_reply("this is fine")

    assert routing == "rag"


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


def test_krio_greeting_gets_krio_welcome():
    reply, intent, routing = reply_engine.select_reply("Kushɛ")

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
    assert "1. Fees" in reply


def test_affirmative_continues_last_topic(monkeypatch):
    monkeypatch.setattr(
        reply_engine, "rag_try_answer", lambda _query: "Fees: NLE 5,760 per semester."
    )

    reply, intent, routing = reply_engine.select_reply("yes", last_intent="fees")

    assert routing == "followup"
    assert intent == "fees"
    assert "5,760" in reply


def test_affirmative_falls_back_to_canned_topic_reply(monkeypatch):
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)

    reply, intent, routing = reply_engine.select_reply("ok please", last_intent="programmes")

    assert routing == "followup"
    assert intent == "programmes"
    assert "Information Technology" in reply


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
