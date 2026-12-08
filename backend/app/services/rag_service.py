"""Hybrid RAG answer generation.

Flow: Track A keyword retrieval (and optional Track B vectors) over the
knowledge base, then a short answer synthesized from the retrieved chunks by
the existing free Groq client. Any failure, timeout, or low-confidence result
returns ``None`` from :func:`try_answer` so the reply engine can continue to its
general LLM step and, finally, the exact static fallback text.

The public :func:`answer` keeps the original ``(query, conversation_id) -> str``
contract and never raises.
"""

from __future__ import annotations

import logging
import queue
import re
import threading

from app.config import settings
from app.database import SessionLocal
from app.services import retrieval, structured_info
from app.services.llm_service import answer as llm_answer
from app.services.reply_format import menu_block

logger = logging.getLogger(__name__)

FALLBACK_TEXT = (
    "I'm still learning about Limkokwing University, so I may not have that "
    "answer yet.\n\n"
    + menu_block()
    + "\n\nA staff member will follow up on anything else."
)

MAX_CONTEXT_CHARS = 3200
MAX_SOURCE_CHARS = 800
# Retrieve enough chunks to surface whole programme/fee lists even when the
# deployment's RAG_TOP_K env var is set lower.
MIN_TOP_K = 6


def _compact(text: str) -> str:
    return " ".join((text or "").split())


def _source_line(index: int, title: str, category: str | None) -> str:
    label = title.strip() or "Knowledge base"
    if category:
        label = f"{label} ({category})"
    return f"[{index}] {label}"


def _format_context(chunks: list[retrieval.RetrievedChunk]) -> str:
    blocks: list[str] = []
    used = 0
    for index, chunk in enumerate(chunks, start=1):
        body = _compact(chunk.content)
        if not body:
            continue
        block = f"{_source_line(index, chunk.title, chunk.category)}\n{body}"
        if used + len(block) > MAX_CONTEXT_CHARS:
            remaining = max(0, MAX_CONTEXT_CHARS - used)
            if remaining < 120:
                break
            block = block[:remaining]
        blocks.append(block)
        used += len(block)
        if used >= MAX_CONTEXT_CHARS:
            break
    return "\n\n".join(blocks)


_PARAGRAPH_CHARS = 420


def _split_paragraphs(text: str) -> str:
    """Break a long snippet into short, readable paragraphs."""
    sentences = [part for part in re.split(r"(?<=[.!?])\s+", text) if part]
    paragraphs: list[str] = []
    current = ""
    for sentence in sentences:
        candidate = f"{current} {sentence}".strip()
        if current and len(candidate) > _PARAGRAPH_CHARS:
            paragraphs.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        paragraphs.append(current)
    return "\n\n".join(paragraphs)


def _extractive_answer(chunks: list[retrieval.RetrievedChunk]) -> str:
    """Deterministic fallback when the LLM is unavailable but retrieval hit."""
    top = chunks[0]
    snippet = _compact(top.content)[:MAX_SOURCE_CHARS]
    if snippet and not snippet.endswith((".", "!", "?")):
        snippet += "."
    return _split_paragraphs(snippet)


def _synthesize(query: str, chunks: list[retrieval.RetrievedChunk]) -> str | None:
    context = _format_context(chunks)
    if not context:
        return None

    generated = llm_answer(query, context=context)
    if generated:
        return generated
    return _extractive_answer(chunks)


def _run_pipeline(
    query: str,
    conversation_id: str | None,
    db,
    programme: str | None = None,
) -> str | None:
    if not settings.RAG_ENABLED:
        return None

    owned_session = False
    if db is None:
        if SessionLocal is None:
            return None
        db = SessionLocal()
        owned_session = True

    try:
        structured = structured_info.answer(db, query, programme=programme)
        if structured:
            logger.info(
                "Structured answer query=%r conversation=%s", query, conversation_id
            )
            return structured

        chunks = retrieval.search(
            db,
            query,
            top_k=max(int(settings.RAG_TOP_K), MIN_TOP_K),
            min_score=float(settings.RAG_MIN_SCORE),
        )
        if not chunks:
            return None

        best = max(chunk.score for chunk in chunks)
        if best < float(settings.RAG_MIN_SCORE):
            return None

        answer = _synthesize(query, chunks)
        logger.info(
            "RAG answer query=%r conversation=%s chunks=%s score=%.3f",
            query,
            conversation_id,
            len(chunks),
            best,
        )
        return answer
    except Exception:  # noqa: BLE001 - RAG must never break the webhook
        logger.exception("RAG pipeline failed for query=%r", query)
        return None
    finally:
        if owned_session:
            db.close()


def _run_with_timeout(
    query: str, conversation_id: str | None, programme: str | None = None
) -> str | None:
    """Bound the whole pipeline (retrieval + LLM) by RAG_TIMEOUT_SECONDS."""
    timeout = float(settings.RAG_TIMEOUT_SECONDS)
    if timeout <= 0:
        return _run_pipeline(query, conversation_id, None, programme=programme)

    results: queue.Queue[str | None] = queue.Queue(maxsize=1)

    def worker() -> None:
        try:
            results.put(_run_pipeline(query, conversation_id, None, programme=programme))
        except Exception:  # noqa: BLE001 - never leak from the worker thread
            logger.exception("RAG worker failed for query=%r", query)
            results.put(None)

    thread = threading.Thread(target=worker, name="rag-answer", daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        logger.warning("RAG timed out after %.1fs for query=%r", timeout, query)
        return None

    try:
        return results.get_nowait()
    except queue.Empty:
        return None


def try_answer(
    query: str,
    conversation_id: str | None = None,
    db=None,
    student=None,
) -> str | None:
    """Return a grounded answer or ``None`` when confidence/track/failure says stop.

    ``student`` is only read for its ``programme`` so the fee answer can be
    narrowed to that student's tier; no ORM object crosses a worker thread.
    """
    if not (query or "").strip():
        return None

    programme = (getattr(student, "programme", None) or "").strip() or None

    if db is not None:
        return _run_pipeline(query, conversation_id, db, programme=programme)
    if SessionLocal is None:
        return None
    return _run_with_timeout(query, conversation_id, programme=programme)


def answer(query: str, conversation_id: str | None = None) -> str:
    """Backward-compatible entry point; always returns usable text."""
    try:
        generated = try_answer(query, conversation_id=conversation_id)
    except Exception:  # noqa: BLE001 - belt and braces for the webhook
        logger.exception("RAG answer wrapper failed for query=%r", query)
        generated = None
    return generated or FALLBACK_TEXT
