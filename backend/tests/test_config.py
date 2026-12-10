from app import config


def test_database_url_normalizes_plain_postgres(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL", "postgres://user:pass@host:6543/db?sslmode=require"
    )
    assert config._database_url() == (
        "postgresql+psycopg://user:pass@host:6543/db?sslmode=require"
    )


def test_database_url_normalizes_psycopg2_url(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg2://user:pass@host/db")
    assert config._database_url() == "postgresql+psycopg://user:pass@host/db"


def test_database_url_preserves_psycopg_url(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://user:pass@host/db")
    assert config._database_url() == "postgresql+psycopg://user:pass@host/db"


def test_database_url_preserves_sqlite(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./test.db")
    assert config._database_url() == "sqlite:///./test.db"
