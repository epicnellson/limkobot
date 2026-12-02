from app.models import Chunk
from app.routers import documents
from app.schemas.document import DocumentCreate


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


def _payload():
    return DocumentCreate(
        title="Fee Schedule",
        source_type="txt",
        category="fees",
        content="Fee paragraph. " * 40,
    )


def test_create_document_auto_chunks(monkeypatch):
    monkeypatch.setattr(documents.ingest_service.embeddings, "is_enabled", lambda: False)
    db = _FakeDB()

    document = documents.create_document(_payload(), _admin=None, db=db)

    assert document.chunked is True
    chunks = [obj for obj in db.added if isinstance(obj, Chunk)]
    assert chunks
    assert all(chunk.document_id == document.id for chunk in chunks)


def test_create_document_survives_rechunk_failure(monkeypatch):
    def _boom(db, document):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(documents.ingest_service, "rechunk_document", _boom)
    db = _FakeDB()

    document = documents.create_document(_payload(), _admin=None, db=db)

    assert document.chunked is False
    assert db.commits == 1
