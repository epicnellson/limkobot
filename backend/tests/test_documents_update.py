from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.models import Chunk
from app.routers import documents
from app.schemas.document import DocumentUpdate


class _FakeQuery:
    def __init__(self, chunks):
        self.chunks = chunks

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def delete(self, **kwargs):
        return 0

    def all(self):
        return list(self.chunks)


class _FakeDB:
    def __init__(self, document, chunks=None):
        self.document = document
        self.chunks = chunks or []
        self.added = []
        self.deleted = []
        self.commits = 0

    def get(self, model, key):
        return self.document

    def query(self, model):
        return _FakeQuery(self.chunks)

    def add(self, obj):
        self.added.append(obj)

    def delete(self, obj):
        self.deleted.append(obj)

    def commit(self):
        self.commits += 1

    def refresh(self, obj):
        return None

    def rollback(self):
        return None


@pytest.fixture(autouse=True)
def _no_embeddings(monkeypatch):
    monkeypatch.setattr(documents.ingest_service.embeddings, "is_enabled", lambda: False)


@pytest.fixture
def cache_clears(monkeypatch):
    from app.services import answer_cache, retrieval

    calls = []
    monkeypatch.setattr(retrieval, "clear_cache", lambda: calls.append("retrieval"))
    monkeypatch.setattr(answer_cache, "clear", lambda: calls.append("answers"))
    return calls


def _document():
    return SimpleNamespace(
        id=uuid4(),
        title="Fee Schedule",
        source_type="manual",
        source_url=None,
        category="fees",
        content="Fee paragraph. " * 30,
        chunked=True,
    )


def test_update_metadata_refreshes_chunk_metadata(cache_clears):
    document = _document()
    chunks = [
        SimpleNamespace(document_id=document.id, metadata_={"title": "Fee Schedule"}),
        SimpleNamespace(document_id=document.id, metadata_={"title": "Fee Schedule"}),
    ]
    db = _FakeDB(document, chunks)

    result = documents.update_document(
        document.id, DocumentUpdate(title="2026 Fees", category="Fees"), _admin=None, db=db
    )

    assert result.title == "2026 Fees"
    assert result.category == "Fees"
    assert all(chunk.metadata_["title"] == "2026 Fees" for chunk in chunks)
    assert all(chunk.metadata_["category"] == "Fees" for chunk in chunks)
    assert cache_clears == ["retrieval", "answers"]


def test_update_content_rechunks_document(cache_clears):
    document = _document()
    db = _FakeDB(document)

    result = documents.update_document(
        document.id,
        DocumentUpdate(content="Updated fee paragraph. " * 30),
        _admin=None,
        db=db,
    )

    assert result.chunked is True
    added_chunks = [obj for obj in db.added if isinstance(obj, Chunk)]
    assert added_chunks
    assert all(chunk.document_id == document.id for chunk in added_chunks)
    assert cache_clears == ["retrieval", "answers"]


@pytest.mark.parametrize(
    "payload",
    [
        DocumentUpdate(title="   "),
        DocumentUpdate(content="   "),
        DocumentUpdate(category="x" * 51),
    ],
)
def test_update_rejects_invalid_fields(payload):
    document = _document()
    db = _FakeDB(document)

    with pytest.raises(HTTPException) as excinfo:
        documents.update_document(document.id, payload, _admin=None, db=db)

    assert excinfo.value.status_code == 422
    assert db.commits == 0


def test_delete_document_clears_caches(cache_clears):
    document = _document()
    db = _FakeDB(document)

    documents.delete_document(document.id, _admin=None, db=db)

    assert db.deleted == [document]
    assert db.commits == 1
    assert cache_clears == ["retrieval", "answers"]
