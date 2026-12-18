from app.services import memory_store, reply_engine, sentiment


def test_negative_message_is_scored_and_flagged():
    result = sentiment.score_message("This is a bad service")

    assert result.flagged is True
    assert result.label == "distressed"
    assert result.score <= sentiment.DISTRESS_THRESHOLD
    assert result.severity in {"high", "medium"}


def test_substring_inside_another_word_does_not_flag():
    result = sentiment.score_message("I lost my badge")

    assert result.flagged is False
    assert result.label == "neutral"
    assert result.score == 0.0


def test_positive_message_scores_positive():
    result = sentiment.score_message("Thank you, very helpful")

    assert result.label == "positive"
    assert result.score > 0
    assert result.flagged is False


def test_negation_flips_positive_word():
    result = sentiment.score_message("This is not good")

    assert result.score < 0


def test_memory_store_scores_every_message(monkeypatch):
    memory_store.reset()
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query, **kwargs: None)

    result = memory_store.ask("155501234567", "Hello")

    assert result["user_message"]["sentiment_score"] == 0.0
    assert memory_store.list_flags() == []


def test_memory_store_flags_distress_and_stores_score(monkeypatch):
    memory_store.reset()
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query, **kwargs: None)

    result = memory_store.ask("155501234567", "This service is terrible")

    assert result["user_message"]["sentiment_score"] <= sentiment.DISTRESS_THRESHOLD
    flags = memory_store.list_flags()
    assert len(flags) == 1
    assert flags[0]["severity"] in {"high", "medium"}
