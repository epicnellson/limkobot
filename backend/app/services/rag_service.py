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
import time

from app.config import settings
from app.database import SessionLocal
from app.services import answer_cache, retrieval, structured_info
from app.services.llm_service import answer as llm_answer
from app.services.reply_format import FLOW_END_TEXT

logger = logging.getLogger(__name__)

FALLBACK_TEXT = (
    "I couldn't find that in the university information I have. If you want, "
    "reply YES and I'll pass your question to a staff member.\n\n"
    + FLOW_END_TEXT
)

MAX_CONTEXT_CHARS = 4800
MAX_SOURCE_CHARS = 800
# Retrieve enough chunks to surface whole programme/fee lists even when the
# deployment's RAG_TOP_K env var is set lower.
MIN_TOP_K = 8

# Retrieval threads abandoned by a timeout keep their database session until
# they finish, so cap how many can exist at once. Excess requests degrade to the
# rules/fallback path immediately instead of queueing more threads.
_MAX_CONCURRENT = threading.BoundedSemaphore(
    max(1, int(getattr(settings, "RAG_MAX_CONCURRENCY", 8)))
)


_LAST_SOURCES = threading.local()


def clear_last_sources() -> None:
    """Forget the chunks cited by the previous RAG call on this thread."""
    _LAST_SOURCES.chunks = ()


def last_sources() -> list[retrieval.RetrievedChunk]:
    """Chunks cited by the last successful RAG call on this thread."""
    return list(getattr(_LAST_SOURCES, "chunks", ()) or ())


def _remember_sources(chunks) -> None:
    _LAST_SOURCES.chunks = tuple(chunks or ())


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
            remaining = MAX_CONTEXT_CHARS - used
            if remaining < 200:
                break
            # Keep whole lines and whole words: cutting mid-token produced
            # answers like "10:00am to 3:" straight from a truncated context.
            clipped = block[:remaining]
            newline = clipped.rfind("\n")
            if newline >= 120:
                clipped = clipped[:newline]
            else:
                space = clipped.rfind(" ")
                if space >= 120:
                    clipped = clipped[:space]
            block = clipped.rstrip()
        if not block:
            break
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


# University-domain vocabulary. A query whose only topical words are in here is
# treated as "on topic" even when retrieval matched loosely; a query carrying
# words outside it must be found verbatim in the context or it falls back
# instead of answering from an unrelated chunk.
_GENERIC_TERMS = frozenset(
    {
        "limkokwing",
        "university",
        "school",
        "campus",
        "student",
        "students",
        "study",
        "studies",
        "information",
        "info",
        "detail",
        "details",
        "available",
        "offer",
        "offered",
        "offering",
        "list",
        "tell",
        "about",
        "need",
        "want",
        "know",
        "please",
        "help",
        "support",
        "office",
        "staff",
        "phone",
        "number",
        "numbers",
        "email",
        "contact",
        "contacts",
        "location",
        "located",
        "address",
        "venue",
        "directions",
        "fee",
        "fees",
        "tuition",
        "payment",
        "pay",
        "cost",
        "charge",
        "price",
        "application",
        "applications",
        "admission",
        "admissions",
        "apply",
        "entry",
        "register",
        "registration",
        "enrol",
        "enroll",
        "enrolment",
        "enrollment",
        "semester",
        "exam",
        "exams",
        "test",
        "tests",
        "assessment",
        "schedule",
        "timetable",
        "date",
        "dates",
        "deadline",
        "deadlines",
        "programme",
        "programmes",
        "program",
        "programs",
        "course",
        "courses",
        "degree",
        "diploma",
        "certificate",
        "faculty",
        "department",
        "departments",
        "class",
        "classes",
        "portal",
        "document",
        "documents",
        "transcript",
        "prospectus",
        "letter",
        "form",
        "forms",
        "requirement",
        "requirements",
        "process",
        "steps",
        "online",
        "bank",
        "banking",
        "finance",
        "explain",
        "describe",
        "much",
        "many",
        "give",
        "show",
        "year",
        "years",
    }
)


def _stem(word: str) -> str:
    """Crude stem: fold simple plurals, then compare the first five letters."""
    word = (word or "").lower()
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    # "exam" and "examination" share a topic but not a five-letter prefix.
    if word.startswith("exam"):
        return "exam"
    return word[:5]


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9ɛɔã]+", (text or "").lower()))


def _selectable_terms(query: str) -> set[str]:
    words = _words(retrieval.expand_query(query))
    return {
        _stem(word)
        for word in words
        if len(word) >= 3 and word not in retrieval._TITLE_STOPWORDS
    }


def _guard_terms(query: str) -> set[str]:
    words = _words(query)
    return {
        _stem(word)
        for word in words
        if len(word) >= 3
        and word not in retrieval._TITLE_STOPWORDS
        and word not in _GENERIC_TERMS
    }


# Filler that says nothing about which page answers the question. Everything
# else ("deadline", "registration", "semester", "BICT") must actually appear in
# the retrieved text before a generic-sounding query is answered.
_FILLER_TERMS = frozenset(
    {
        "limkokwing",
        "university",
        "school",
        "student",
        "students",
        "information",
        "info",
        "detail",
        "details",
        "tell",
        "about",
        "need",
        "want",
        "know",
        "please",
        "help",
        "support",
        "give",
        "show",
        "much",
        "many",
        "available",
        "offer",
        "offered",
        "offering",
        "list",
        "explain",
        "describe",
        "year",
        "years",
    }
)


def _specific_terms(query: str) -> set[str]:
    """Topical query words that must be grounded when there is no rare guard."""
    words = _words(query)
    return {
        _stem(word)
        for word in words
        if len(word) >= 3
        and word not in retrieval._TITLE_STOPWORDS
        and word not in _FILLER_TERMS
    }


def _chunk_blob(chunks: list[retrieval.RetrievedChunk], limit: int | None = None) -> str:
    selected = chunks if limit is None else chunks[:limit]
    return " ".join(
        _compact(f"{chunk.title} {chunk.content}") for chunk in selected
    )


def _is_off_topic(query: str, chunks: list[retrieval.RetrievedChunk]) -> bool:
    """True when the retrieved text does not support the question's own words.

    Off-vocabulary words (``noun``) only need one match, because the rest of the
    sentence is filler. A query made entirely of university vocabulary
    ("deadline for registration") gets no such guard, so every specific word
    must be present; otherwise unrelated fee text at 0.42 would be answered as
    though it were the registration deadline.
    """
    if not chunks:
        return True
    guard = _guard_terms(query)
    blob = _chunk_blob(chunks)
    if guard:
        return not _contains_any(blob, guard)
    specific = _specific_terms(query)
    return bool(specific) and not _covers_guard(blob, specific)


def _contains_any(blob: str, stems: set[str]) -> bool:
    if not stems:
        return False
    return bool(stems & {_stem(word) for word in _words(blob)})


def _covers_guard(blob: str, guard: set[str]) -> bool:
    """True when every off-vocabulary guard stem appears in the blob."""
    if not guard:
        return True
    return guard <= {_stem(word) for word in _words(blob)}


def _extractive_answer(
    query: str, chunks: list[retrieval.RetrievedChunk]
) -> str | None:
    """Deterministic answer from the retrieved chunks when no LLM is available."""
    if not chunks:
        return None

    if _is_off_topic(query, chunks[:3]):
        logger.info("Extractive answer rejected as off-topic query_chars=%d", len(query))
        return None

    terms = _selectable_terms(query)
    units: list[str] = []
    seen: set[str] = set()

    def add(unit: str) -> None:
        text = _compact(unit)
        if text and text.lower() not in seen:
            seen.add(text.lower())
            units.append(text)

    for chunk in chunks[:3]:
        for raw_line in (chunk.content or "").splitlines():
            line = _compact(raw_line)
            if not line:
                continue
            if terms and len(line) <= 320 and _contains_any(line.lower(), terms):
                add(line)
            else:
                for sentence in re.split(r"(?<=[.!?])\s+", line):
                    if terms and _contains_any(sentence.lower(), terms):
                        add(sentence)
            if sum(len(unit) for unit in units) >= 1200:
                break
        if sum(len(unit) for unit in units) >= 1200:
            break

    if units:
        text = "\n".join(units)[:1200].strip()
        if text and not text.endswith((".", "!", "?")):
            text += "."
        return _split_paragraphs(text)

    # The query was on-topic but no sentence matched its words closely; keep the
    # previous behaviour of answering from the highest-scored chunk.
    top = chunks[0]
    snippet = _compact(top.content)[:MAX_SOURCE_CHARS]
    if snippet and not snippet.endswith((".", "!", "?")):
        snippet += "."
    return _split_paragraphs(snippet)


def _synthesize(
    query: str,
    chunks: list[retrieval.RetrievedChunk],
    timeout: float | None = None,
    profile: str | None = None,
    conversation_history: str | None = None,
) -> str | None:
    context = _format_context(chunks)
    if not context:
        return None

    if timeout is None:
        generated = llm_answer(
            query,
            context=context,
            student_profile=profile,
            conversation_history=conversation_history,
        )
    else:
        generated = llm_answer(
            query,
            context=context,
            timeout=timeout,
            student_profile=profile,
            conversation_history=conversation_history,
        )
    if generated:
        return generated
    return _extractive_answer(query, chunks)


def _run_pipeline(
    query: str,
    conversation_id: str | None,
    db,
    programme: str | None = None,
    deadline: float | None = None,
    profile: str | None = None,
    conversation_history: str | None = None,
) -> str | None:
    _remember_sources(())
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
                "Structured answer query_chars=%d conversation=%s",
                len(query),
                conversation_id,
            )
            return structured

        cached = (
            None
            if conversation_history
            else answer_cache.get(query, programme=programme)
        )
        if cached:
            logger.info(
                "Answer cache hit query_chars=%d conversation=%s",
                len(query),
                conversation_id,
            )
            return cached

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

        # Loose fuzzy matches can clear MIN_SCORE for an unrelated question
        # ("What is a noun" matching an admissions page). If the retrieved text
        # does not contain the question's own words, treat it as off-topic and
        # let the caller answer generally instead of handing the model context
        # that will make it refuse.
        if _is_off_topic(query, chunks):
            logger.info("RAG skipped off-topic query_chars=%d", len(query))
            return None

        # Bound the LLM synthesis to whatever remains of the outer RAG budget so
        # the worker finishes (and falls back to the extractive answer) instead
        # of overrunning the timeout and triggering a second, redundant LLM call.
        llm_timeout = None if deadline is None else max(0.5, deadline - time.monotonic())
        answer = _synthesize(
            query,
            chunks,
            timeout=llm_timeout,
            profile=profile,
            conversation_history=conversation_history,
        )
        if answer and not conversation_history:
            answer_cache.put(query, answer, programme=programme)
        if answer:
            _remember_sources(chunks)
        logger.info(
            "RAG answer query_chars=%d conversation=%s chunks=%s score=%.3f",
            len(query),
            conversation_id,
            len(chunks),
            best,
        )
        return answer
    except Exception:  # noqa: BLE001 - RAG must never break the webhook
        logger.exception("RAG pipeline failed query_chars=%d", len(query))
        return None
    finally:
        if owned_session:
            db.close()


def _run_with_timeout(
    query: str,
    conversation_id: str | None,
    programme: str | None = None,
    profile: str | None = None,
    conversation_history: str | None = None,
) -> str | None:
    """Bound the whole pipeline (retrieval + LLM) by RAG_TIMEOUT_SECONDS."""
    timeout = float(settings.RAG_TIMEOUT_SECONDS)
    if timeout <= 0:
        return _run_pipeline(
            query,
            conversation_id,
            None,
            programme=programme,
            profile=profile,
            conversation_history=conversation_history,
        )

    if not _MAX_CONCURRENT.acquire(blocking=False):
        logger.warning("RAG concurrency limit reached; skipping query_chars=%d", len(query))
        return None

    results: queue.Queue[tuple[str | None, tuple]] = queue.Queue(maxsize=1)

    # Reserve a small margin so the worker's LLM call plus queue hand-off finish
    # before the join deadline, avoiding an abandoned thread and a duplicate LLM
    # call from the reply engine's own fallback.
    deadline = time.monotonic() + max(0.0, timeout - 1.5)

    def worker() -> None:
        try:
            answer = _run_pipeline(
                query,
                conversation_id,
                None,
                programme=programme,
                deadline=deadline,
                profile=profile,
                conversation_history=conversation_history,
            )
            results.put((answer, tuple(last_sources()) if answer else ()))
        except Exception:  # noqa: BLE001 - never leak from the worker thread
            logger.exception("RAG worker failed query_chars=%d", len(query))
            results.put((None, ()))
        finally:
            _MAX_CONCURRENT.release()

    thread = threading.Thread(target=worker, name="rag-answer", daemon=True)
    try:
        thread.start()
    except RuntimeError:
        _MAX_CONCURRENT.release()
        logger.exception("Could not start RAG worker query_chars=%d", len(query))
        return None

    thread.join(timeout)
    if thread.is_alive():
        logger.warning("RAG timed out after %.1fs query_chars=%d", timeout, len(query))
        return None

    try:
        answer, chunks = results.get_nowait()
    except queue.Empty:
        return None
    _remember_sources(chunks)
    return answer


def _profile_text(student) -> str | None:
    """One-line verified profile for the answer prompt; placeholders skipped."""
    if student is None:
        return None
    verified = getattr(student, "otp_verified", False) is True
    name = (getattr(student, "full_name", None) or "").strip()
    if not verified or not name or name.lower().startswith("whatsapp "):
        name = ""
    parts: list[str] = []
    if name:
        parts.append(f"Name: {name}")
    programme = (getattr(student, "programme", None) or "").strip()
    if programme:
        parts.append(f"Programme: {programme}")
    semester = str(getattr(student, "semester", None) or "").strip()
    if semester:
        parts.append(f"Semester: {semester}")
    student_id = (
        (getattr(student, "id_number", None) or "").strip() if verified else ""
    )
    if student_id:
        parts.append(f"Student ID: {student_id}")
    return "; ".join(parts) or None


def try_answer(
    query: str,
    conversation_id: str | None = None,
    db=None,
    student=None,
    conversation_history: str | None = None,
) -> str | None:
    """Return a grounded answer or ``None`` when confidence/track/failure says stop.

    ``student`` is only read for its ``programme`` so the fee answer can be
    narrowed to that student's tier; no ORM object crosses a worker thread.
    ``conversation_history`` is a plain-text transcript of the recent exchange.
    """
    if not (query or "").strip():
        return None

    programme = (getattr(student, "programme", None) or "").strip() or None
    profile = _profile_text(student)

    if db is not None:
        return _run_pipeline(
            query,
            conversation_id,
            db,
            programme=programme,
            profile=profile,
            conversation_history=conversation_history,
        )
    if SessionLocal is None:
        return None
    return _run_with_timeout(
        query,
        conversation_id,
        programme=programme,
        profile=profile,
        conversation_history=conversation_history,
    )


def answer(query: str, conversation_id: str | None = None) -> str:
    """Backward-compatible entry point; always returns usable text."""
    try:
        generated = try_answer(query, conversation_id=conversation_id)
    except Exception:  # noqa: BLE001 - belt and braces for the webhook
        logger.exception("RAG answer wrapper failed query_chars=%d", len(query))
        generated = None
    return generated or FALLBACK_TEXT
