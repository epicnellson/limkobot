from starlette.testclient import TestClient

import main as main_module
from main import app


def test_root():
    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert response.json()["message"] == "LimkoBot API is running"


def test_health():
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "healthy"
        assert response.json()["uptime_seconds"] >= 0


def test_health_db_unconfigured_returns_503(monkeypatch):
    monkeypatch.setattr(main_module, "engine", None)
    with TestClient(app) as client:
        response = client.get("/health/db")
    assert response.status_code == 503


def test_health_db_ok(monkeypatch):
    class _FakeConnection:
        def execute(self, *args, **kwargs):
            return None

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class _FakeEngine:
        def connect(self):
            return _FakeConnection()

    monkeypatch.setattr(main_module, "engine", _FakeEngine())
    with TestClient(app) as client:
        response = client.get("/health/db")
    assert response.status_code == 200
    assert response.json()["database"] == "ok"


def test_health_db_unreachable_returns_503(monkeypatch):
    class _BoomEngine:
        def connect(self):
            raise RuntimeError("db down")

    monkeypatch.setattr(main_module, "engine", _BoomEngine())
    with TestClient(app) as client:
        response = client.get("/health/db")
    assert response.status_code == 503
