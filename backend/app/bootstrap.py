"""Create tables and seed the dashboard administrator when a database exists.

The webhook must stay reachable even if Supabase is down, so every failure here
is logged and swallowed instead of aborting application startup.
"""

import logging
import threading
from pathlib import Path

from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import models  # noqa: F401  (registers metadata before create_all)
from app.config import settings
from app.database import Base, SessionLocal, engine
from app.models import User
from app.services.auth_service import hash_password
from app.services.privacy import mask_email

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def ensure_admin(db: Session) -> User | None:
    """Idempotently create the admin account described by ADMIN_EMAIL/PASSWORD."""
    email = settings.ADMIN_EMAIL.strip().lower()
    password = settings.ADMIN_PASSWORD
    if not email or not password:
        logger.warning("ADMIN_EMAIL/ADMIN_PASSWORD not set; no admin account seeded")
        return None

    user = db.query(User).filter(func.lower(User.email) == email).first()
    if user is not None:
        if not user.hashed_password:
            user.hashed_password = hash_password(password)
            db.commit()
            logger.info("Set password for existing account %s", mask_email(email))
        return user

    user = User(
        phone=settings.ADMIN_PHONE,
        email=email,
        full_name=settings.ADMIN_NAME,
        role="admin",
        is_verified=True,
        hashed_password=hash_password(password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    logger.info("Seeded admin account %s", mask_email(email))
    return user


def _applied_migrations(connection) -> set[str]:
    """Create the ledger if needed and return the migration names recorded in it."""
    connection.exec_driver_sql(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "name VARCHAR(255) PRIMARY KEY, "
        "applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
    )
    rows = connection.exec_driver_sql("SELECT name FROM schema_migrations").fetchall()
    return {str(row[0]) for row in rows}


def _record_migration(connection, name: str) -> None:
    connection.exec_driver_sql(
        "INSERT INTO schema_migrations (name) VALUES (%s) "
        "ON CONFLICT (name) DO NOTHING",
        (name,),
    )


def ensure_schema_migrations() -> None:
    """Apply each additive SQL migration at most once, in filename order.

    A ``schema_migrations`` ledger records what has run, so cold boots no longer
    replay all six scripts. A migration is recorded in the same transaction that
    applies it, so a failed script is retried on the next boot instead of being
    silently skipped.

    Only Postgres is supported. Every error is logged so a missing extension or
    insufficient privilege degrades to "feature unavailable" instead of stopping
    the webhook.
    """
    if engine is None:
        return
    if engine.dialect.name != "postgresql":
        logger.info("Skipping SQL migrations for %s backend", engine.dialect.name)
        return
    if not MIGRATIONS_DIR.exists():
        logger.warning("Migrations directory missing: %s", MIGRATIONS_DIR)
        return

    try:
        with engine.begin() as connection:
            applied = _applied_migrations(connection)
    except Exception as exc:  # noqa: BLE001 - optional feature must not block startup
        logger.error("Could not read migration ledger (%s); replaying all", exc)
        applied = set()

    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if path.name in applied:
            continue
        try:
            statement = path.read_text(encoding="utf-8")
            with engine.begin() as connection:
                connection.exec_driver_sql(statement)
                _record_migration(connection, path.name)
            logger.info("Applied migration %s", path.name)
        except Exception as exc:  # noqa: BLE001 - optional feature must not block startup
            logger.error("Migration %s failed: %s", path.name, exc)


def ensure_rag_schema() -> None:
    """Backwards-compatible alias used by older docs."""
    ensure_schema_migrations()


def _warm_pool() -> None:
    """Open one pooled connection so the first student message is not cold."""
    if engine is None:
        return
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
        logger.info("Database pool connection warmed")
    except Exception as exc:  # noqa: BLE001 - warm-up must not block startup
        logger.warning("Database pool warm-up failed: %s", exc)


def _seed_admin_and_aliases() -> None:
    """Seed the dashboard admin and programme aliases off the startup critical path."""
    if SessionLocal is None:
        return
    try:
        with SessionLocal() as db:
            ensure_admin(db)
            from app.services.programme_aliases import ensure_aliases

            try:
                if ensure_aliases(db):
                    db.commit()
            except SQLAlchemyError as exc:
                db.rollback()
                logger.warning("Programme alias harvest failed: %s", exc)
    except SQLAlchemyError as exc:
        logger.error("Deferred database seed failed: %s", exc)


def _log_schema_drift() -> None:
    """Warn loudly when a mapped column is absent from an existing table.

    ``create_all`` never adds columns to tables that already exist, so a model
    change without a matching migration would otherwise fail every query and
    silently degrade chat replies. This is a diagnostic only.
    """
    if engine is None:
        return
    try:
        from sqlalchemy import inspect

        inspector = inspect(engine)
        for table_name, table in Base.metadata.tables.items():
            if not inspector.has_table(table_name):
                logger.error("Schema drift: table %s is missing", table_name)
                continue
            present = {column["name"] for column in inspector.get_columns(table_name)}
            missing = sorted({column.name for column in table.columns} - present)
            if missing:
                logger.error(
                    "Schema drift: %s is missing columns %s; queries will fail",
                    table_name,
                    ", ".join(missing),
                )
    except Exception as exc:  # noqa: BLE001 - diagnostics must not block startup
        logger.warning("Could not inspect database schema: %s", exc)


def init_database() -> None:
    if engine is None or SessionLocal is None:
        logger.warning("DATABASE_URL not set; skipping table creation and admin seed")
        return

    try:
        Base.metadata.create_all(bind=engine)
        ensure_schema_migrations()
        _log_schema_drift()
        _warm_pool()
    except SQLAlchemyError as exc:
        logger.error("Database bootstrap failed: %s", exc)
        return

    # Seeding is idempotent and not required to accept traffic, so keep it off
    # the cold-start path. Failures are handled inside the helper.
    threading.Thread(
        target=_seed_admin_and_aliases, name="db-seed", daemon=True
    ).start()
