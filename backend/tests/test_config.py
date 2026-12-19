from app import config
import pytest

from app.config import settings
from main import _check_production_secrets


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


def test_production_requires_jwt_secret(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", "change-me-in-production")
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "abc")
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        _check_production_secrets()


def test_production_requires_whatsapp_app_secret(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", "a-strong-secret-value-that-is-long-enough")
    monkeypatch.delenv("WHATSAPP_APP_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="WHATSAPP_APP_SECRET"):
        _check_production_secrets()


def test_production_rejects_short_jwt_secret(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", "x" * 31)
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "abc")
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        _check_production_secrets()


def test_production_accepts_32_character_jwt_secret(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", "x" * 32)
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "abc")
    _check_production_secrets()


def test_development_allows_weak_secret(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", "short")
    monkeypatch.delenv("WHATSAPP_APP_SECRET", raising=False)
    _check_production_secrets()
