import logging

from fastapi import HTTPException, status
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings
from app.services import timing

logger = logging.getLogger(__name__)


@event.listens_for(Engine, "before_cursor_execute")
def _count_statement(*_args) -> None:
    """Feed the per-message SQL counter used by the timing instrumentation."""
    timing.record_query()


class Base(DeclarativeBase):
    pass


def _build_engine():
    """A broken DATABASE_URL or missing driver must not stop the app from serving."""
    try:
        connect_args = {}
        if settings.DATABASE_URL.startswith("postgresql"):
            connect_args["connect_timeout"] = settings.DB_CONNECT_TIMEOUT_SECONDS
            # Supabase's transaction pooler (port 6543) multiplexes sessions, so
            # server-side prepared statements must stay disabled.
            if ":6543" in settings.DATABASE_URL:
                connect_args["prepare_threshold"] = None

        engine_kwargs = {"pool_pre_ping": True, "connect_args": connect_args}
        # Queue-pool sizing only applies to networked databases; SQLite uses a
        # different pool class that rejects these options.
        if not settings.DATABASE_URL.startswith("sqlite"):
            engine_kwargs.update(
                pool_size=settings.DB_POOL_SIZE,
                max_overflow=settings.DB_MAX_OVERFLOW,
                pool_timeout=settings.DB_POOL_TIMEOUT_SECONDS,
                pool_recycle=settings.DB_POOL_RECYCLE_SECONDS,
                pool_use_lifo=True,
            )
        return create_engine(settings.DATABASE_URL, **engine_kwargs)
    except Exception as exc:  # noqa: BLE001 - log and degrade to database-less mode
        logger.error("Could not create database engine: %s", exc)
        return None


if settings.DATABASE_URL:
    engine = _build_engine()
    SessionLocal = (
        sessionmaker(autocommit=False, autoflush=False, bind=engine)
        if engine is not None
        else None
    )
else:
    engine = None
    SessionLocal = None


def get_db():
    if SessionLocal is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not configured (set DATABASE_URL)",
        )
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
