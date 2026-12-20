import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.bootstrap import init_database
from app.config import JWT_SECRET_MIN_LENGTH, settings
from app.database import engine, warm_pool
from app.services import job_worker, media_service, timing, voice_service
from app.routers import (
    admin,
    auth,
    chat,
    conversations,
    documents,
    messages,
    support,
    webhook,
)


def _configure_logging() -> None:
    """Make INFO logs visible; Render sets no root logging level by default."""
    level = getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO)
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
        root.addHandler(handler)
    root.setLevel(level)


_configure_logging()

logger = logging.getLogger(__name__)

_PRODUCTION_ENVIRONMENTS = frozenset({"production", "prod"})
_DEFAULT_JWT_SECRETS = frozenset(
    {"", "change-me-in-production", "your_secret_key_here", "secret"}
)


def _check_production_secrets() -> None:
    """Refuse to boot production with default secrets or unsigned webhooks."""
    if settings.ENVIRONMENT not in _PRODUCTION_ENVIRONMENTS:
        return
    if (
        settings.JWT_SECRET_KEY in _DEFAULT_JWT_SECRETS
        or len(settings.JWT_SECRET_KEY or "") < JWT_SECRET_MIN_LENGTH
    ):
        raise RuntimeError(
            "JWT_SECRET_KEY must be set to a strong secret of at least "
            f"{JWT_SECRET_MIN_LENGTH} characters when ENVIRONMENT=production"
        )
    if not os.getenv("WHATSAPP_APP_SECRET", "").strip():
        raise RuntimeError(
            "WHATSAPP_APP_SECRET must be set when ENVIRONMENT=production so "
            "WhatsApp webhook signatures are verified"
        )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info(
        "LimkoBot %s starting (pid=%s, process up %.1fs)",
        settings.APP_VERSION,
        os.getpid(),
        timing.seconds_since_start(),
    )
    init_database()
    # Pay the TLS/pooler handshake at boot instead of on the first WhatsApp
    # message, where it competes with the RAG timeout.
    try:
        warm_pool()
    except Exception as exc:  # noqa: BLE001 - pre-warm must never block boot
        logger.warning("Could not pre-warm database pool: %s", exc)
    _check_production_secrets()
    if not (settings.OPENAI_API_KEY or settings.GROQ_API_KEY):
        logger.warning(
            "No LLM key configured (OPENAI_API_KEY/GROQ_API_KEY); answers use "
            "retrieval and extractive fallbacks only"
        )
    if settings.RAG_EMBEDDINGS_ENABLED and not settings.EMBEDDINGS_API_KEY:
        logger.warning(
            "RAG_EMBEDDINGS_ENABLED is on but EMBEDDINGS_API_KEY is empty; "
            "vector search is disabled"
        )
    if not media_service.is_configured():
        logger.warning(
            "Media storage not configured (SUPABASE_URL/SUPABASE_SERVICE_ROLE_KEY); "
            "attachments are disabled and /admin/media uploads return 503"
        )
    # Emitted at WARNING because no global logging level is configured; this
    # guarantees the wiring summary shows in Render logs regardless of level.
    try:
        logger.warning("Voice wiring at startup: %s", voice_service.startup_summary())
    except Exception as exc:  # noqa: BLE001 - startup logging must never block boot
        logger.warning("Could not log voice wiring: %s", exc)
    try:
        job_worker.start_worker()
    except Exception as exc:  # noqa: BLE001 - worker startup must never block boot
        logger.warning("Could not start job worker: %s", exc)
    yield
    job_worker.stop_worker()


app = FastAPI(
    title=settings.APP_NAME,
    description="Hybrid RAG WhatsApp Chatbot for Limkokwing University",
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

# CORS for the admin dashboard. Auth is bearer-token based, never cookie based,
# so credentials stay off; set CORS_ORIGINS to restrict the allowed origins.
_cors_origins = settings.cors_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins or ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(webhook.router)
app.include_router(auth.router)
app.include_router(chat.router)
app.include_router(conversations.router)
app.include_router(messages.router)
app.include_router(documents.router)
app.include_router(admin.router)
app.include_router(support.router)


@app.get("/")
async def root():
    return {"message": "LimkoBot API is running"}


@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "version": settings.APP_VERSION,
        "uptime_seconds": round(timing.seconds_since_start(), 1),
    }


@app.get("/health/db")
async def health_db():
    """Liveness probe that also touches the database.

    Point an external uptime monitor here so both Render and Supabase stay warm
    (Supabase pauses free projects after ~7 days without database activity).
    """
    if engine is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not configured (set DATABASE_URL)",
        )
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - health probe reports, never crashes
        logger.warning("Database health check failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unreachable",
        )
    return {"status": "healthy", "database": "ok"}
