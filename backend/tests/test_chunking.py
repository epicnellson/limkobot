import pytest

from app.services.chunking import chunk_text, extract_pdf_text


def test_chunk_text_empty_returns_empty():
    assert chunk_text("") == []
    assert chunk_text("   \n\n  ") == []


def test_chunk_text_respects_max_chars():
    text = "Programme details are available. " * 40
    chunks = chunk_text(text, max_chars=80, overlap=20)

    assert chunks
    assert all(len(chunk) <= 80 for chunk in chunks)
    assert all(chunk.strip() for chunk in chunks)


def test_chunk_text_is_deterministic():
    text = "Fees are due before registration. " * 20

    first = chunk_text(text, max_chars=100, overlap=10)
    second = chunk_text(text, max_chars=100, overlap=10)

    assert first == second


def test_chunk_text_hard_splits_long_token():
    chunks = chunk_text("x" * 100, max_chars=30, overlap=5)

    assert chunks
    assert all(len(chunk) <= 30 for chunk in chunks)


def test_chunk_text_rejects_non_positive_max():
    with pytest.raises(ValueError):
        chunk_text("hello", max_chars=0)


def test_extract_pdf_text_rejects_garbage():
    pytest.importorskip("pypdf")

    with pytest.raises(ValueError):
        extract_pdf_text(b"this is not a pdf")
