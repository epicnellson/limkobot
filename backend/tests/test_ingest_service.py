from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.models import Chunk
from app.services import ingest_service


class _FakeQuery:
    def filter(self, *args, **kwargs):
        return self

    def delete(self, **kwargs):
        return 0


class _FakeDB:
    def __init__(self):
        self.added = []
        self.commits = 0
        self.executed = []

    def query(self, *args, **kwargs):
        return _FakeQuery()

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.commits += 1

    def refresh(self, obj):
        return None

    def execute(self, *args, **kwargs):
        self.executed.append(args)
        return None

    def rollback(self):
        return None


@pytest.fixture(autouse=True)
def _no_embeddings(monkeypatch):
    monkeypatch.setattr(ingest_service.embeddings, "is_enabled", lambda: False)


def _document(content="Fee paragraph. " * 30):
    return SimpleNamespace(
        id=uuid4(),
        title="Fee Schedule",
        category="fees",
        content=content,
        chunked=False,
    )


def test_rechunk_replaces_chunks_and_marks_document():
    db = _FakeDB()
    document = _document()

    count = ingest_service.rechunk_document(db, document)

    assert count >= 1
    assert document.chunked is True
    assert count == len(db.added)
    assert all(isinstance(chunk, Chunk) for chunk in db.added)
    assert all(chunk.document_id == document.id for chunk in db.added)
    assert all(chunk.metadata_["title"] == "Fee Schedule" for chunk in db.added)
    assert db.executed == []


def test_rechunk_empty_content_creates_no_chunks():
    db = _FakeDB()
    document = _document(content="   ")

    count = ingest_service.rechunk_document(db, document)

    assert count == 0
    assert db.added == []
    assert document.chunked is True


def test_rechunk_clears_retrieval_and_answer_caches(monkeypatch):
    from app.services import answer_cache, retrieval

    calls = []
    monkeypatch.setattr(retrieval, "clear_cache", lambda: calls.append("retrieval"))
    monkeypatch.setattr(answer_cache, "clear", lambda: calls.append("answers"))

    ingest_service.rechunk_document(_FakeDB(), _document())

    assert calls == ["retrieval", "answers"]


def test_rechunk_indexes_class_lists():
    db = _FakeDB()
    document = SimpleNamespace(
        id=uuid4(),
        title="Sem 1_Class_List",
        category="Academics",
        content=(
            "ATTENDANCE LIST\n"
            "NO. ID NUMBER FULL NAME GENDER CODE DATE SIGNATURE\n"
            "1 905005840 Victoria Sally Sesay Female REG-877693"
        ),
        chunked=False,
    )

    count = ingest_service.rechunk_document(db, document)

    assert count >= 1
    assert document.chunked is True
    assert db.added
    assert all(chunk.document_id == document.id for chunk in db.added)
    assert db.executed == []


def test_ingest_pdf_bytes_creates_chunked_document(monkeypatch):
    monkeypatch.setattr(
        ingest_service, "extract_pdf_text", lambda data: "Extracted fee text. " * 20
    )
    db = _FakeDB()

    document = ingest_service.ingest_pdf_bytes(
        db, b"%PDF-1.4 fake", title="  Fees  ", category="fees"
    )

    assert document.source_type == "pdf"
    assert document.title == "Fees"
    assert document.category == "fees"
    assert document.content.startswith("Extracted fee text")
    assert document.chunked is True
    assert db.added


def test_ingest_pdf_bytes_enriches_class_list_metadata(monkeypatch):
    text = (
        "SEMESTER 3 CLASS LIST\n"
        "PROGRAMME: BSc Software Engineering\n"
        "1. John Doe 12345\n"
    )
    monkeypatch.setattr(ingest_service, "extract_pdf_text", lambda data: text)
    db = _FakeDB()

    document = ingest_service.ingest_pdf_bytes(
        db, b"%PDF-1.4 fake", title="Semester 3 Class List"
    )

    assert document.category == "Academics"
    assert document.content.startswith("[Auto-detected metadata]")
    assert "Semester(s): 3" in document.content
    assert "BSc Software Engineering" in document.content


@pytest.mark.parametrize(
    "kwargs",
    [
        {"title": ""},
        {"title": "Ok", "content_type": "text/plain"},
        {"title": "Ok", "max_bytes": 1},
        {"title": "Ok", "category": "x" * 51},
    ],
)
def test_ingest_pdf_bytes_rejects_invalid_input(kwargs):
    with pytest.raises(ValueError):
        ingest_service.ingest_pdf_bytes(_FakeDB(), b"%PDF-1.4 fake", **kwargs)


def test_ingest_pdf_bytes_rejects_empty_upload():
    with pytest.raises(ValueError):
        ingest_service.ingest_pdf_bytes(_FakeDB(), b"", title="Ok")


def test_ingest_pdf_bytes_rejects_pdf_without_text(monkeypatch):
    monkeypatch.setattr(ingest_service, "extract_pdf_text", lambda data: "")

    with pytest.raises(ValueError):
        ingest_service.ingest_pdf_bytes(_FakeDB(), b"%PDF-1.4 fake", title="Ok")
