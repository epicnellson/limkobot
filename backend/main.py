import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.bootstrap import init_database
from app.config import settings
from app.database import engine
from app.services import voice_service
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


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_database()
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
    # Emitted at WARNING because no global logging level is configured; this
    # guarantees the wiring summary shows in Render logs regardless of level.
    try:
        logger.warning("Voice wiring at startup: %s", voice_service.startup_summary())
    except Exception as exc:  # noqa: BLE001 - startup logging must never block boot
        logger.warning("Could not log voice wiring: %s", exc)
    yield


app = FastAPI(
    title=settings.APP_NAME,
    description="Hybrid RAG WhatsApp Chatbot for Limkokwing University",
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

# CORS for admin dashboard
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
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
    return {"status": "healthy", "version": settings.APP_VERSION}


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
