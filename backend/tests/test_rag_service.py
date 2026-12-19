import pytest

from app.services import rag_service, retrieval


def _chunk(score: float = 0.9) -> retrieval.RetrievedChunk:
    return retrieval.RetrievedChunk(
        chunk_id="chunk-1",
        document_id="doc-1",
        title="Fee Schedule 2026",
        category="fees",
        content="Tuition is USD 1000 per semester for local students.",
        score=score,
    )


@pytest.fixture(autouse=True)
def _rag_settings(monkeypatch):
    monkeypatch.setattr(rag_service.settings, "RAG_ENABLED", True)
    monkeypatch.setattr(rag_service.settings, "RAG_MIN_SCORE", 0.15)


def test_try_answer_disabled_returns_none(monkeypatch):
    monkeypatch.setattr(rag_service.settings, "RAG_ENABLED", False)

    assert rag_service.try_answer("fees", db=object()) is None


def test_try_answer_uses_synthesized_llm_reply(monkeypatch):
    monkeypatch.setattr(
        rag_service.retrieval, "search", lambda db, q, **kw: [_chunk()]
    )
    monkeypatch.setattr(
        rag_service,
        "llm_answer",
        lambda query, context=None, **kwargs: "Grounded answer",
    )

    assert rag_service.try_answer("fees", db=object()) == "Grounded answer"


def test_try_answer_returns_none_without_hits(monkeypatch):
    monkeypatch.setattr(rag_service.retrieval, "search", lambda db, q, **kw: [])

    assert rag_service.try_answer("fees", db=object()) is None


def test_try_answer_rejects_low_confidence(monkeypatch):
    monkeypatch.setattr(
        rag_service.retrieval, "search", lambda db, q, **kw: [_chunk(score=0.01)]
    )
    monkeypatch.setattr(rag_service, "llm_answer", lambda *a, **k: "should not run")

    assert rag_service.try_answer("fees", db=object()) is None


def test_try_answer_falls_back_to_extractive_when_llm_fails(monkeypatch):
    monkeypatch.setattr(
        rag_service.retrieval, "search", lambda db, q, **kw: [_chunk()]
    )
    monkeypatch.setattr(rag_service, "llm_answer", lambda *a, **k: None)

    reply = rag_service.try_answer("fees", db=object())

    assert "Tuition is USD 1000" in reply
    assert "Source:" not in reply


def test_answer_returns_exact_fallback_when_pipeline_returns_none(monkeypatch):
    monkeypatch.setattr(rag_service, "try_answer", lambda *a, **k: None)

    assert rag_service.answer("anything") == rag_service.FALLBACK_TEXT


def test_answer_never_raises(monkeypatch):
    def _boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(rag_service, "try_answer", _boom)

    assert rag_service.answer("anything") == rag_service.FALLBACK_TEXT


def test_pipeline_bounds_llm_timeout_to_deadline(monkeypatch):
    import time

    captured = {}
    monkeypatch.setattr(
        rag_service.retrieval, "search", lambda db, q, **kw: [_chunk()]
    )

    def fake_llm(query, context=None, timeout=None, **kwargs):
        captured["timeout"] = timeout
        return "Grounded answer"

    monkeypatch.setattr(rag_service, "llm_answer", fake_llm)
    deadline = time.monotonic() + 5

    result = rag_service._run_pipeline("fees", None, object(), deadline=deadline)

    assert result == "Grounded answer"
    assert captured["timeout"] is not None
    assert 0 < captured["timeout"] <= 5


def test_pipeline_without_deadline_uses_default_llm_timeout(monkeypatch):
    captured = {}
    monkeypatch.setattr(
        rag_service.retrieval, "search", lambda db, q, **kw: [_chunk()]
    )

    def fake_llm(query, context=None, timeout=None, **kwargs):
        captured["timeout"] = timeout
        return "Grounded answer"

    monkeypatch.setattr(rag_service, "llm_answer", fake_llm)

    assert rag_service._run_pipeline("fees", None, object()) == "Grounded answer"
    assert captured["timeout"] is None


def test_pipeline_returns_cached_answer(monkeypatch):
    monkeypatch.setattr(rag_service.structured_info, "answer", lambda *a, **k: None)
    monkeypatch.setattr(
        rag_service.answer_cache, "get", lambda *a, **k: "Cached answer"
    )

    def _boom(*args, **kwargs):
        raise AssertionError("retrieval should not run on a cache hit")

    monkeypatch.setattr(rag_service.retrieval, "search", _boom)

    assert rag_service._run_pipeline("fees", None, object()) == "Cached answer"


def test_pipeline_stores_synthesized_answer(monkeypatch):
    stored = {}
    monkeypatch.setattr(rag_service.structured_info, "answer", lambda *a, **k: None)
    monkeypatch.setattr(rag_service.answer_cache, "get", lambda *a, **k: None)
    monkeypatch.setattr(
        rag_service.answer_cache,
        "put",
        lambda query, answer, **kwargs: stored.update(query=query, answer=answer),
    )
    monkeypatch.setattr(
        rag_service.retrieval, "search", lambda db, q, **kw: [_chunk()]
    )
    monkeypatch.setattr(rag_service, "llm_answer", lambda *a, **k: "Fresh answer")

    assert rag_service._run_pipeline("fees", None, object()) == "Fresh answer"
    assert stored == {"query": "fees", "answer": "Fresh answer"}


def test_pipeline_skips_off_topic_query(monkeypatch):
    called = {}

    def fake_llm(*args, **kwargs):
        called["ran"] = True
        return "should not run"

    monkeypatch.setattr(
        rag_service.retrieval, "search", lambda db, q, **kw: [_chunk(score=0.22)]
    )
    monkeypatch.setattr(rag_service, "llm_answer", fake_llm)

    assert rag_service._run_pipeline("What is a noun", None, object()) is None
    assert "ran" not in called


def test_pipeline_keeps_on_topic_query_with_matching_term(monkeypatch):
    chunk = retrieval.RetrievedChunk(
        chunk_id="chunk-2",
        document_id="doc-2",
        title="Leadership",
        category="university",
        content="The Vice Chancellor welcomes new students every semester.",
        score=0.5,
    )
    monkeypatch.setattr(
        rag_service.retrieval, "search", lambda db, q, **kw: [chunk]
    )
    monkeypatch.setattr(rag_service, "llm_answer", lambda *a, **k: "Grounded")

    assert (
        rag_service._run_pipeline("who is the vice chancellor", None, object())
        == "Grounded"
    )


def test_format_context_never_cuts_a_word_in_half(monkeypatch):
    monkeypatch.setattr(rag_service, "MAX_CONTEXT_CHARS", 260)
    long_line = "Tuition 10:00am to 3:00pm " + ("word " * 100)
    chunk = retrieval.RetrievedChunk(
        chunk_id="c",
        document_id="d",
        title="Hours",
        category=None,
        content=long_line,
        score=0.9,
    )

    context = rag_service._format_context([chunk])

    assert not context.endswith("wor")
    assert context.split()[-1] in {"word", "3:00pm"}


def test_pipeline_skips_generic_query_without_grounding_terms(monkeypatch):
    called = {}

    def fake_llm(*args, **kwargs):
        called["ran"] = True
        return "should not run"

    monkeypatch.setattr(
        rag_service.retrieval, "search", lambda db, q, **kw: [_chunk(score=0.42)]
    )
    monkeypatch.setattr(rag_service, "llm_answer", fake_llm)

    assert (
        rag_service._run_pipeline(
            "What is the deadline for registration", None, object()
        )
        is None
    )
    assert "ran" not in called


def test_pipeline_answers_generic_query_when_terms_grounded(monkeypatch):
    chunk = retrieval.RetrievedChunk(
        chunk_id="chunk-3",
        document_id="doc-3",
        title="Registration",
        category="registration",
        content="Registration deadline for semester 1 is 30 September.",
        score=0.45,
    )
    monkeypatch.setattr(
        rag_service.retrieval, "search", lambda db, q, **kw: [chunk]
    )
    monkeypatch.setattr(rag_service, "llm_answer", lambda *a, **k: "Grounded")

    assert (
        rag_service._run_pipeline(
            "What is the deadline for registration", None, object()
        )
        == "Grounded"
    )


def test_specific_terms_fold_plurals():
    assert rag_service._specific_terms("fees") == {"fee"}


def test_pipeline_passes_history_to_llm_and_bypasses_cache(monkeypatch):
    captured = {}

    def _no_cache(*args, **kwargs):
        raise AssertionError("answer cache must be bypassed when history is present")

    monkeypatch.setattr(rag_service.structured_info, "answer", lambda *a, **k: None)
    monkeypatch.setattr(rag_service.answer_cache, "get", _no_cache)
    monkeypatch.setattr(rag_service.answer_cache, "put", _no_cache)
    monkeypatch.setattr(
        rag_service.retrieval, "search", lambda db, q, **kw: [_chunk()]
    )

    def fake_llm(query, context=None, **kwargs):
        captured["history"] = kwargs.get("conversation_history")
        return "Grounded with history"

    monkeypatch.setattr(rag_service, "llm_answer", fake_llm)

    result = rag_service._run_pipeline(
        "fees",
        None,
        object(),
        conversation_history="Student: How much are fees?",
    )

    assert result == "Grounded with history"
    assert captured["history"] == "Student: How much are fees?"


def test_try_answer_forwards_conversation_history(monkeypatch):
    captured = {}

    def fake_pipeline(*args, **kwargs):
        captured["history"] = kwargs.get("conversation_history")
        return "Answer"

    monkeypatch.setattr(rag_service, "_run_pipeline", fake_pipeline)

    result = rag_service.try_answer(
        "fees", db=object(), conversation_history="Student: hi\nLimkoBot: hello"
    )

    assert result == "Answer"
    assert captured["history"] == "Student: hi\nLimkoBot: hello"


def test_pipeline_closes_owned_session_when_retrieval_raises(monkeypatch):
    class _Db:
        closed = False

        def close(self):
            self.closed = True

    db = _Db()
    monkeypatch.setattr(rag_service, "SessionLocal", lambda: db)
    monkeypatch.setattr(rag_service.structured_info, "answer", lambda *a, **k: None)
    monkeypatch.setattr(rag_service.answer_cache, "get", lambda *a, **k: None)

    def _boom(*args, **kwargs):
        raise RuntimeError("pooler down")

    monkeypatch.setattr(rag_service.retrieval, "search", _boom)

    assert rag_service._run_pipeline("fees", None, None) is None
    assert db.closed is True


def test_run_with_timeout_releases_slot_after_abandoned_worker(monkeypatch):
    import time

    monkeypatch.setattr(rag_service.settings, "RAG_TIMEOUT_SECONDS", 0.2)

    def slow_pipeline(*args, **kwargs):
        time.sleep(0.5)
        return "late answer"

    monkeypatch.setattr(rag_service, "_run_pipeline", slow_pipeline)

    started = time.monotonic()
    assert rag_service._run_with_timeout("fees", None) is None
    assert time.monotonic() - started < 0.5

    deadline = time.monotonic() + 3
    acquired = False
    while time.monotonic() < deadline:
        if rag_service._MAX_CONCURRENT.acquire(blocking=False):
            acquired = True
            break
        time.sleep(0.02)

    assert acquired is True
    rag_service._MAX_CONCURRENT.release()
