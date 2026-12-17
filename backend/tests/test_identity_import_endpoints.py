"""Admin endpoints for the registered-phone roster import."""

from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.database import get_db
from app.dependencies import require_admin
from app.models import Student
from app.services import identity_import
from main import app

client = TestClient(app)


class _Query:
    def __init__(self, rows):
        self._rows = rows

    def filter(self, *criteria):
        return self

    def order_by(self, *args):
        return self

    def limit(self, count):
        return self

    def all(self):
        return list(self._rows)


class _Session:
    def __init__(self):
        self.added = []
        self.commits = 0

    def query(self, model=None):
        if model is Student:
            return _Query([])
        return _Query(
            [row for row in self.added if model is None or isinstance(row, model)]
        )

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.commits += 1

    def rollback(self):
        pass


def _install(session):
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[require_admin] = lambda: SimpleNamespace(
        id=None, role="admin"
    )


def _remove():
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(require_admin, None)


def test_preview_then_apply_and_list_history():
    session = _Session()
    _install(session)
    try:
        files = {
            "file": (
                "roster.csv",
                b"Student ID,Phone Number,Full Name\n905004466,076123456,Aminata Kamara\n",
                "text/csv",
            )
        }

        preview = client.post(
            "/admin/registered-phones/import",
            files=files,
            data={"dry_run": "true"},
        )
        assert preview.status_code == 200
        body = preview.json()
        assert body["dry_run"] is True
        assert body["created"] == 1
        assert session.commits == 0

        applied = client.post(
            "/admin/registered-phones/import",
            files=files,
            data={"dry_run": "false"},
        )
        assert applied.status_code == 200
        applied_body = applied.json()
        assert applied_body["dry_run"] is False
        assert applied_body["import_id"]
        assert session.commits == 1

        history = client.get("/admin/registered-phones/imports")
        assert history.status_code == 200
        entries = history.json()
        assert len(entries) == 1
        assert entries[0]["filename"] == "roster.csv"
        assert entries[0]["created"] == 1
    finally:
        _remove()


def test_preview_accepts_column_overrides_and_rejects_bad_files():
    session = _Session()
    _install(session)
    try:
        files = {
            "file": (
                "roster.csv",
                b"Candidate Ref,Contact\n905004466,076123456\n",
                "text/csv",
            )
        }
        response = client.post(
            "/admin/registered-phones/import",
            files=files,
            data={
                "dry_run": "true",
                "id_column": "Candidate Ref",
                "phone_column": "Contact",
            },
        )
        assert response.status_code == 200
        assert response.json()["created"] == 1

        bad = client.post(
            "/admin/registered-phones/import",
            files={"file": ("empty.csv", b"Name,Notes\nA,hello\n", "text/csv")},
            data={"dry_run": "true"},
        )
        assert bad.status_code == 422
        assert "student ID" in bad.json()["detail"]
    finally:
        _remove()


def test_oversized_roster_is_rejected(monkeypatch):
    session = _Session()
    _install(session)
    monkeypatch.setattr(identity_import, "MAX_IMPORT_BYTES", 32)
    try:
        response = client.post(
            "/admin/registered-phones/import",
            files={"file": ("big.csv", b"x" * 64, "text/csv")},
            data={"dry_run": "true"},
        )
        assert response.status_code == 413
    finally:
        _remove()
