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
        rag_service, "llm_answer", lambda query, context=None: "Grounded answer"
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
    assert "Fee Schedule 2026" in reply


def test_answer_returns_exact_fallback_when_pipeline_returns_none(monkeypatch):
    monkeypatch.setattr(rag_service, "try_answer", lambda *a, **k: None)

    assert rag_service.answer("anything") == rag_service.FALLBACK_TEXT


def test_answer_never_raises(monkeypatch):
    def _boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(rag_service, "try_answer", _boom)

    assert rag_service.answer("anything") == rag_service.FALLBACK_TEXT
