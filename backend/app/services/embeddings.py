"""Optional embedding provider for RAG Track B.

Disabled by default (``RAG_EMBEDDINGS_ENABLED=false``). Track A keyword
retrieval never depends on this module; every failure here returns ``None`` so
callers can fall back to keyword search. No local model is loaded, which keeps
the Render free instance within its memory budget.
"""

from __future__ import annotations

import logging
import math

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

EMBEDDINGS_TIMEOUT_SECONDS = 6


def is_enabled() -> bool:
    return bool(
        settings.RAG_EMBEDDINGS_ENABLED
        and settings.EMBEDDINGS_API_KEY
        and settings.EMBEDDINGS_BASE_URL
        and settings.EMBEDDINGS_MODEL
    )


def embed_text(text: str) -> list[float] | None:
    """Return an embedding vector or ``None`` when Track B is unavailable."""
    text = (text or "").strip()
    if not text or not is_enabled():
        return None

    vectors = embed_texts([text])
    if not vectors:
        return None
    return vectors[0]


def embed_texts(texts: list[str]) -> list[list[float]] | None:
    if not texts or not is_enabled():
        return None

    url = f"{settings.EMBEDDINGS_BASE_URL.rstrip('/')}/embeddings"
    headers = {"Authorization": f"Bearer {settings.EMBEDDINGS_API_KEY}"}
    payload: dict = {"model": settings.EMBEDDINGS_MODEL, "input": texts}
    # text-embedding-3-* supports squeezing vectors to the DB column width.
    if settings.EMBEDDINGS_MODEL.startswith("text-embedding-3"):
        payload["dimensions"] = int(settings.EMBEDDINGS_DIMENSIONS)

    try:
        with httpx.Client(timeout=EMBEDDINGS_TIMEOUT_SECONDS) as client:
            response = client.post(url, headers=headers, json=payload)
    except Exception:  # noqa: BLE001 - Track B is best-effort
        logger.exception("Embedding request failed")
        return None

    if response.status_code >= 400:
        logger.warning("Embedding HTTP %s", response.status_code)
        return None

    try:
        data = response.json().get("data") or []
        ordered = sorted(data, key=lambda item: item.get("index", 0))
        vectors = [list(item["embedding"]) for item in ordered]
    except Exception:  # noqa: BLE001 - malformed provider response
        logger.exception("Embedding response was not usable")
        return None

    if len(vectors) != len(texts):
        return None
    return vectors


def cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def parse_vector(value) -> list[float] | None:
    """Parse a pgvector textual value such as ``[0.1,0.2]`` when needed."""
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return [float(item) for item in value]
    if isinstance(value, str):
        stripped = value.strip().strip("[]")
        if not stripped:
            return []
        try:
            return [float(part) for part in stripped.split(",")]
        except ValueError:
            return None
    return None
