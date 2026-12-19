from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.database import get_db
from app.dependencies import require_admin
from app.services import faculty_import, finance_import, menu_service
from main import app

client = TestClient(app)


class _Session:
    def rollback(self):
        pass


def _install(session=None):
    app.dependency_overrides[get_db] = lambda: session or _Session()
    app.dependency_overrides[require_admin] = lambda: SimpleNamespace(
        id=None, role="admin"
    )


def _remove():
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(require_admin, None)


def test_menu_get_and_update(monkeypatch):
    updates_seen = []

    def fake_update(updates, db):
        updates_seen.extend(updates)
        return menu_service.default_items()

    monkeypatch.setattr(
        menu_service, "admin_items", lambda db: menu_service.default_items()
    )
    monkeypatch.setattr(menu_service, "update_items", fake_update)
    _install()
    try:
        listed = client.get("/admin/menu")
        assert listed.status_code == 200
        assert len(listed.json()) == 9

        updated = client.put(
            "/admin/menu",
            json=[{"key": "fees", "title": "Tuition", "enabled": False}],
        )
        assert updated.status_code == 200
        assert updates_seen == [{"key": "fees", "title": "Tuition", "enabled": False}]
    finally:
        _remove()


def test_menu_update_validation_error_returns_422(monkeypatch):
    def fake_update(updates, db):
        raise ValueError("unknown menu key: nope")

    monkeypatch.setattr(menu_service, "update_items", fake_update)
    _install()
    try:
        response = client.put("/admin/menu", json=[{"key": "nope", "title": "X"}])
        assert response.status_code == 422
        assert "unknown menu key" in response.json()["detail"]
    finally:
        _remove()


def test_faculty_list_and_import(monkeypatch):
    monkeypatch.setattr(
        "app.routers.admin.faculty_service.load_departments",
        lambda db: [{"code": "DICT", "name": "ICT", "programmes": []}],
    )
    captured = {}

    def fake_run(db, content, dry_run=True):
        captured["content"] = content
        captured["dry_run"] = dry_run
        return {"dry_run": dry_run, "departments": 1, "created": 1, "updated": 0}

    monkeypatch.setattr(faculty_import, "run_import", fake_run)
    _install()
    try:
        listed = client.get("/admin/faculty")
        assert listed.status_code == 200
        assert listed.json()["departments"][0]["code"] == "DICT"

        response = client.post(
            "/admin/faculty/import",
            files={"file": ("faculty.csv", b"Code,Name\nDICT,ICT\n", "text/csv")},
            data={"dry_run": "true"},
        )
        assert response.status_code == 200
        assert response.json()["dry_run"] is True
        assert captured["dry_run"] is True
        assert b"DICT" in captured["content"]
    finally:
        _remove()


def test_faculty_import_bad_file_returns_422(monkeypatch):
    def fake_run(db, content, dry_run=True):
        raise faculty_import.ImportFormatError("The file is empty.")

    monkeypatch.setattr(faculty_import, "run_import", fake_run)
    _install()
    try:
        response = client.post(
            "/admin/faculty/import",
            files={"file": ("faculty.csv", b"", "text/csv")},
            data={"dry_run": "true"},
        )
        assert response.status_code == 422
    finally:
        _remove()


def test_finance_import_returns_report(monkeypatch):
    captured = {}

    def fake_run(db, content, dry_run=True):
        captured["dry_run"] = dry_run
        return {
            "dry_run": dry_run,
            "rows": 1,
            "created": 1,
            "updated": 0,
            "errors": [],
            "preview": [],
        }

    monkeypatch.setattr(finance_import, "run_import", fake_run)
    _install()
    try:
        response = client.post(
            "/admin/finance/import",
            files={"file": ("finance.csv", b"Student ID\n905004466\n", "text/csv")},
            data={"dry_run": "false"},
        )
        assert response.status_code == 200
        assert response.json()["created"] == 1
        assert captured["dry_run"] is False
    finally:
        _remove()
