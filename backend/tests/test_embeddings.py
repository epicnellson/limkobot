from app.services import embeddings


def test_disabled_provider_returns_none(monkeypatch):
    monkeypatch.setattr(embeddings.settings, "RAG_EMBEDDINGS_ENABLED", False)

    assert embeddings.is_enabled() is False
    assert embeddings.embed_text("hello") is None
    assert embeddings.embed_texts(["hello"]) is None


def test_cosine_edges():
    assert embeddings.cosine([], []) == 0.0
    assert embeddings.cosine([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert embeddings.cosine([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert embeddings.cosine([0.0, 0.0], [1.0, 1.0]) == 0.0


def test_parse_vector_formats():
    assert embeddings.parse_vector("[0.5, 0.25]") == [0.5, 0.25]
    assert embeddings.parse_vector("[]") == []
    assert embeddings.parse_vector(None) is None
    assert embeddings.parse_vector("[not-a-number]") is None
