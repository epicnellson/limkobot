import pytest

from app import database
from app.config import settings


def test_connect_args_for_sqlite_are_empty():
    assert database.connect_args_for("sqlite:///./test.db") == {}
    assert database.connect_args_for("") == {}


def test_connect_args_for_postgres_sets_keepalives_and_timeouts():
    args = database.connect_args_for("postgresql+psycopg://u:p@host:5432/db")

    assert args["connect_timeout"] == settings.DB_CONNECT_TIMEOUT_SECONDS
    assert args["application_name"] == settings.DB_APPLICATION_NAME
    assert args["keepalives"] == "1"
    assert args["keepalives_idle"] == str(settings.DB_KEEPALIVE_IDLE_SECONDS)
    assert args["keepalives_interval"] == str(
        settings.DB_KEEPALIVE_INTERVAL_SECONDS
    )
    assert args["keepalives_count"] == str(settings.DB_KEEPALIVE_COUNT)
    assert (
        f"statement_timeout={int(settings.DB_STATEMENT_TIMEOUT_MS)}"
        in args["options"]
    )
    assert (
        "idle_in_transaction_session_timeout="
        f"{int(settings.DB_IDLE_TX_TIMEOUT_MS)}"
        in args["options"]
    )
    assert "prepare_threshold" not in args


def test_connect_args_disable_prepared_statements_for_transaction_pooler():
    args = database.connect_args_for("postgresql+psycopg://u:p@host:6543/db")

    assert args["prepare_threshold"] is None


class _FakeConnection:
    def __init__(self, tracker, *, fail=False):
        self._tracker = tracker
        self._fail = fail
        self.closed = False

    def execute(self, *args, **kwargs):
        if self._fail:
            raise RuntimeError("pooler unavailable")
        return None

    def close(self):
        self.closed = True
        self._tracker["live"] -= 1


class _FakeEngine:
    def __init__(self, *, fail=False):
        self._fail = fail
        self._tracker = {"live": 0, "peak": 0}
        self.connections = []

    def connect(self):
        conn = _FakeConnection(self._tracker, fail=self._fail)
        self._tracker["live"] += 1
        self._tracker["peak"] = max(self._tracker["peak"], self._tracker["live"])
        self.connections.append(conn)
        return conn


def test_warm_pool_opens_connections_simultaneously_and_releases_them(monkeypatch):
    fake_engine = _FakeEngine()
    monkeypatch.setattr(database, "engine", fake_engine)

    warmed = database.warm_pool(3)

    assert warmed == 3
    assert fake_engine._tracker["peak"] == 3
    assert fake_engine._tracker["live"] == 0
    assert all(conn.closed for conn in fake_engine.connections)


def test_warm_pool_returns_zero_when_database_is_unconfigured(monkeypatch):
    monkeypatch.setattr(database, "engine", None)

    assert database.warm_pool(3) == 0


def test_warm_pool_swallows_connection_failures(monkeypatch):
    fake_engine = _FakeEngine(fail=True)
    monkeypatch.setattr(database, "engine", fake_engine)

    assert database.warm_pool(2) == 0
    assert fake_engine._tracker["live"] == 0


def test_warm_pool_disabled_with_zero_connections(monkeypatch):
    fake_engine = _FakeEngine()
    monkeypatch.setattr(database, "engine", fake_engine)

    assert database.warm_pool(0) == 0
    assert fake_engine.connections == []


@pytest.mark.parametrize("url", ["postgres://u:p@h/db", "postgresql://u:p@h/db"])
def test_connect_args_apply_to_plain_postgres_prefixes(url):
    assert database.connect_args_for(url)["keepalives"] == "1"
