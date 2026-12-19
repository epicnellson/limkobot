import logging

from fastapi import HTTPException, status
from sqlalchemy import create_engine, event, text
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


def connect_args_for(url: str) -> dict:
    """Build DBAPI connect arguments for a SQLAlchemy URL.

    Postgres gets libpq keepalives and server-side statement timeouts so a slow
    pooler cannot pin a connection past the RAG budget. Supabase's transaction
    pooler (port 6543) multiplexes sessions, so prepared statements stay off.
    """
    if not url.startswith(("postgresql", "postgres://")):
        return {}

    args: dict = {
        "connect_timeout": settings.DB_CONNECT_TIMEOUT_SECONDS,
        "application_name": settings.DB_APPLICATION_NAME,
        # libpq reads these as conninfo strings.
        "keepalives": "1",
        "keepalives_idle": str(settings.DB_KEEPALIVE_IDLE_SECONDS),
        "keepalives_interval": str(settings.DB_KEEPALIVE_INTERVAL_SECONDS),
        "keepalives_count": str(settings.DB_KEEPALIVE_COUNT),
        "options": (
            f"-c statement_timeout={int(settings.DB_STATEMENT_TIMEOUT_MS)} "
            "-c idle_in_transaction_session_timeout="
            f"{int(settings.DB_IDLE_TX_TIMEOUT_MS)}"
        ),
    }
    if ":6543" in url:
        args["prepare_threshold"] = None
    return args


def _build_engine():
    """A broken DATABASE_URL or missing driver must not stop the app from serving."""
    try:
        engine_kwargs = {
            "pool_pre_ping": True,
            "connect_args": connect_args_for(settings.DATABASE_URL),
        }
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


def warm_pool(connections: int | None = None) -> int:
    """Open a few pooled connections at startup to absorb the cold handshake.

    The connections are held simultaneously so the pool actually creates new
    ones, then returned. Failures are logged and never block boot: the app must
    still start when the database is temporarily unreachable.
    """
    if engine is None:
        return 0
    if connections is None:
        connections = settings.DB_POOL_PREWARM_CONNECTIONS
    if connections <= 0:
        return 0

    held = []
    try:
        for _ in range(connections):
            held.append(engine.connect())
        for conn in held:
            conn.execute(text("SELECT 1"))
        logger.info("Database pool pre-warmed with %d connection(s)", len(held))
        return len(held)
    except Exception as exc:  # noqa: BLE001 - startup must survive a cold database
        logger.warning("Database pool pre-warm failed: %s", exc)
        return 0
    finally:
        for conn in held:
            try:
                conn.close()
            except Exception:  # noqa: BLE001 - cleanup is best effort
                logger.debug("Could not release pre-warm connection", exc_info=True)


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
