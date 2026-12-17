"""Hybrid keyword retrieval over knowledge-base chunks (RAG Track A).

Ranking combines Postgres full-text search (``ts_rank_cd`` over a generated
``content_tsv`` column) with ``pg_trgm`` fuzzy similarity, which helps with
short questions and Krio spellings. Every failure path returns an empty list so
the WhatsApp webhook can fall back to its static reply.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import text

from app.config import settings
from app.services import embeddings

logger = logging.getLogger(__name__)

MAX_QUERY_CHARS = 400
MAX_SNIPPET_CHARS = 800
# Postgres rejects NUL and other C0 control bytes in text parameters, so strip
# them at ingress instead of letting one bad message break retrieval.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
STATEMENT_TIMEOUT_MS = 2000
CANDIDATE_LIMIT = 60
VECTOR_CANDIDATE_LIMIT = 200

# At most this many chunks per document reach the answer prompt. Without the cap
# a single fee schedule with many short chunks crowds out every other source.
MAX_CHUNKS_PER_DOCUMENT = 2
# Consecutive chunks from one document are rejoined up to this length, so a
# table split mid-row ("... Semester 1 | Semester 2 |" / "... USD 900 | ...")
# arrives as one readable block.
MAX_MERGED_CHARS = 1600
# Exact programme codes (BICT, DIT, BBM) are strong signals that fuzzy scoring
# otherwise dilutes against long programme lists.
_PROGRAMME_CODE_RE = re.compile(r"\b[A-Z]{2,6}\d{0,3}\b")
EXACT_CODE_BOOST = 0.12

# Attendance sheets and class lists hold student names, IDs and registration
# numbers. Their documents stay available to the structured lookups, but their
# chunks must never be retrieved into an LLM prompt.
_STUDENT_RECORD_FILTER = """
        AND NOT (
            d.title ILIKE '%class%list%'
            OR d.title ILIKE '%update%list%'
            OR d.title ILIKE '%student%list%'
            OR d.title ILIKE '%nominal%roll%'
            OR d.title ILIKE '%attendance%list%'
        )
"""

# Titles are not enough: a class list uploaded as "Academics" or "Registration"
# still carries names and ID numbers. These content checks drop such chunks even
# when the title looks innocent.
_STUDENT_RECORD_HEADER_RE = re.compile(
    r"(?i)\b(?:attendance\s+list|nominal\s+roll|class\s+list|student\s+list|"
    r"id\s+numbers?|student\s+ids?|matric(?:ulation)?(?:\s+numbers?)?|"
    r"registration\s+numbers?)\b"
)
_STUDENT_RECORD_ROW_RE = re.compile(r"(?m)^\s*\d{1,4}\s+\d{6,15}\s+\S+")
_LONG_ID_RE = re.compile(r"\b\d{7,15}\b")


def is_student_record_text(text: str) -> bool:
    """Return True when a chunk looks like a class/attendance roster."""
    content = text or ""
    if not content:
        return False
    if len(_STUDENT_RECORD_ROW_RE.findall(content)) >= 2:
        return True
    if _STUDENT_RECORD_HEADER_RE.search(content):
        ids = {match.group(0) for match in _LONG_ID_RE.finditer(content)}
        if len(ids) >= 2:
            return True
    return False


# Small static synonym map for common English/Krio admissions vocabulary.
SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("fee", "fees", "tuition", "payment", "pay", "cost", "charge", "kɔst", "kost"),
    ("exam", "exams", "test", "tests", "assessment"),
    ("registration", "register", "enrol", "enroll", "enrolment", "enrollment"),
    ("programme", "programmes", "program", "programs", "course", "courses", "degree"),
    ("admission", "admissions", "apply", "application", "entry"),
    ("deadline", "deadlines", "date", "dates", "schedule", "timetable"),
    ("location", "located", "address", "campus", "venue", "directions"),
)

_REVERSE_SYNONYMS: dict[str, tuple[str, ...]] = {}
for _group in SYNONYM_GROUPS:
    for _term in _group:
        _REVERSE_SYNONYMS.setdefault(_term, _group)

# Words that carry no topical signal for a document title. Used to build an
# OR-style title query so a short question like "where is the campus located?"
# can match the "Contact and Campus Enquiries" document even though no single
# chunk repeats every word of the question.
_TITLE_STOPWORDS = frozenset(
    {
        "the", "and", "for", "you", "your", "are", "how", "what", "when",
        "where", "which", "who", "why", "does", "do", "did", "is", "it",
        "to", "of", "in", "on", "at", "a", "an", "i", "my", "we", "our",
        "can", "could", "would", "should", "please", "tell", "me", "about",
        "much", "many", "there", "this", "that", "with", "from", "has",
    }
)


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: Any
    document_id: Any
    title: str
    category: str | None
    content: str
    score: float
    chunk_index: int | None = None


_cache: dict[tuple, tuple[float, list[RetrievedChunk]]] = {}
_cache_lock = threading.Lock()


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def normalize_query(query: str) -> str:
    cleaned = _CONTROL_CHARS.sub("", query or "")
    collapsed = " ".join(cleaned.split())
    return collapsed[:MAX_QUERY_CHARS].strip()


def expand_query(query: str) -> str:
    """Append synonym terms so fuzzy matching can bridge English and Krio."""
    normalized = normalize_query(query)
    if not normalized:
        return ""

    words = re.findall(r"[a-z0-9ɛɔ]+", normalized.lower())
    seen = set(words)
    additions: list[str] = []
    for word in words:
        group = _REVERSE_SYNONYMS.get(word)
        if not group:
            continue
        for term in group:
            if term not in seen:
                seen.add(term)
                additions.append(term)

    if not additions:
        return normalized
    return f"{normalized} {' '.join(additions)}"


def title_or_query(expanded: str) -> str:
    """Build a safe ``to_tsquery`` OR expression of topical tokens for titles."""
    tokens: list[str] = []
    seen: set[str] = set()
    for word in re.findall(r"[a-z0-9]+", (expanded or "").lower()):
        if len(word) < 3 or word in _TITLE_STOPWORDS or word in seen:
            continue
        seen.add(word)
        tokens.append(word)
    return " | ".join(tokens)


def combine_score(
    ts_rank: float,
    trgm: float,
    word_trgm: float = 0.0,
    title_trgm: float = 0.0,
    title_word_trgm: float = 0.0,
    title_hit: float = 0.0,
    content_or_rank: float = 0.0,
) -> float:
    """Normalize full-text and trigram signals into a 0..1 confidence score."""
    try:
        lexical = max(float(ts_rank or 0.0) * 8.0, float(content_or_rank or 0.0) * 2.0)
        fts = min(1.0, max(0.0, lexical))
        fuzzy = max(
            float(trgm or 0.0),
            float(word_trgm or 0.0),
            0.85 * float(title_trgm or 0.0),
            0.85 * float(title_word_trgm or 0.0),
            0.6 * float(title_hit or 0.0),
        )
    except (TypeError, ValueError):
        return 0.0
    return round(min(1.0, 0.45 * fts + 0.55 * fuzzy), 6)


# Topic words that should favour a specific document category. This breaks
# ties between a topical page and a broad notice that merely repeats the words
# ("school fee for diploma in IT" should prefer Fees over Admissions).
_CATEGORY_TERMS: tuple[tuple[str, frozenset[str]], ...] = (
    (
        "Fees",
        frozenset(
            {
                "fee",
                "fees",
                "tuition",
                "payment",
                "pay",
                "cost",
                "costs",
                "charge",
                "charges",
                "kost",
                "k\u0254st",
            }
        ),
    ),
    (
        "Programmes",
        frozenset(
            {
                "programme",
                "programmes",
                "program",
                "programs",
                "course",
                "courses",
                "degree",
                "degrees",
                "diploma",
                "diplomas",
                "certificate",
                "certificates",
            }
        ),
    ),
    (
        "Admissions",
        frozenset(
            {
                "admission",
                "admissions",
                "apply",
                "application",
                "applications",
                "entry",
                "requirement",
                "requirements",
                "credit",
                "credits",
            }
        ),
    ),
    (
        "Student Portal",
        frozenset(
            {
                "portal",
                "activate",
                "activation",
                "login",
                "register",
                "registration",
                "enrol",
                "enroll",
                "enrolment",
                "enrollment",
            }
        ),
    ),
    (
        "University",
        frozenset(
            {
                "campus",
                "location",
                "located",
                "address",
                "contact",
                "phone",
                "email",
                "about",
                "university",
            }
        ),
    ),
    (
        "Academics",
        frozenset(
            {
                "exam",
                "exams",
                "examination",
                "examinations",
                "timetable",
                "timetables",
                "schedule",
            }
        ),
    ),
    (
        "Extracurricular Activities",
        frozenset(
            {
                "extracurricular",
                "extracurriculars",
                "club",
                "clubs",
                "society",
                "societies",
                "sport",
                "sports",
                "athletics",
                "athletic",
                "activity",
                "activities",
                "event",
                "events",
                "recreation",
                "recreational",
                "volunteer",
                "volunteering",
            }
        ),
    ),
)

_CATEGORY_BOOST = 0.08


def category_boosts(query: str) -> dict[str, float]:
    """Return additive ranking boosts for the query's strongest topic."""
    words = set(re.findall(r"[a-z0-9\u0254]+", (query or "").lower()))
    for category, terms in _CATEGORY_TERMS:
        if words & terms:
            return {category: _CATEGORY_BOOST}
    return {}


def _rank_score(query: str, chunk: RetrievedChunk, boosts: dict[str, float]) -> float:
    return (
        chunk.score
        + boosts.get(str(chunk.category or ""), 0.0)
        + _exact_code_bonus(query, chunk)
    )


def _query_codes(query: str) -> set[str]:
    """Uppercase programme codes typed by the student, ignoring stopwords."""
    codes: set[str] = set()
    for match in _PROGRAMME_CODE_RE.finditer(query or ""):
        code = match.group(0).lower()
        if len(code) < 3 or code in _TITLE_STOPWORDS:
            continue
        codes.add(code)
    return codes


def _exact_code_bonus(query: str, chunk: RetrievedChunk) -> float:
    codes = _query_codes(query)
    if not codes:
        return 0.0
    words = set(re.findall(r"[a-z0-9]+", f"{chunk.title} {chunk.content}".lower()))
    return EXACT_CODE_BOOST if codes & words else 0.0


def _cap_per_document(
    chunks: list[RetrievedChunk], limit: int = MAX_CHUNKS_PER_DOCUMENT
) -> list[RetrievedChunk]:
    """Keep only the best ``limit`` chunks per document, preserving order."""
    counts: dict[str, int] = {}
    kept: list[RetrievedChunk] = []
    for chunk in chunks:
        key = str(chunk.document_id)
        if counts.get(key, 0) >= limit:
            continue
        counts[key] = counts.get(key, 0) + 1
        kept.append(chunk)
    return kept


def _merge_adjacent(
    chunks: list[RetrievedChunk], max_chars: int = MAX_MERGED_CHARS
) -> list[RetrievedChunk]:
    """Rejoin runs of consecutive chunks from the same document."""
    if len(chunks) < 2:
        return chunks

    by_document: dict[str, list[RetrievedChunk]] = {}
    for chunk in chunks:
        by_document.setdefault(str(chunk.document_id), []).append(chunk)

    merged: list[RetrievedChunk] = []
    for group in by_document.values():
        ordered = sorted(
            group,
            key=lambda c: (c.chunk_index is None, c.chunk_index or 0),
        )
        runs: list[list[RetrievedChunk]] = []
        for chunk in ordered:
            previous = runs[-1][-1] if runs and runs[-1] else None
            if (
                previous is not None
                and chunk.chunk_index is not None
                and previous.chunk_index is not None
                and chunk.chunk_index == previous.chunk_index + 1
            ):
                runs[-1].append(chunk)
            else:
                runs.append([chunk])

        for run in runs:
            if len(run) == 1:
                merged.append(run[0])
                continue
            base = max(run, key=lambda c: c.score)
            bodies: list[str] = []
            seen: set[str] = set()
            for chunk in run:
                body = str(chunk.content or "").strip()
                if not body or body in seen:
                    continue
                seen.add(body)
                bodies.append(body)
            content = "\n".join(bodies)[:max_chars].strip()
            if not content:
                merged.append(base)
                continue
            merged.append(
                RetrievedChunk(
                    chunk_id=base.chunk_id,
                    document_id=base.document_id,
                    title=base.title,
                    category=base.category,
                    content=content,
                    score=max(chunk.score for chunk in run),
                    chunk_index=run[0].chunk_index,
                )
            )
    return merged


def _normalise_content(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _dedupe_chunks(
    chunks: list[RetrievedChunk], threshold: float = 0.93
) -> list[RetrievedChunk]:
    """Drop chunks whose text repeats one already selected (re-ingested docs)."""
    kept: list[RetrievedChunk] = []
    keys: list[str] = []
    for chunk in chunks:
        key = _normalise_content(chunk.content)
        if not key:
            continue
        if any(
            key == seen or SequenceMatcher(None, key, seen).ratio() >= threshold
            for seen in keys
        ):
            continue
        kept.append(chunk)
        keys.append(key)
    return kept


def _cache_get(key: tuple, ttl: int) -> list[RetrievedChunk] | None:
    if ttl <= 0:
        return None
    with _cache_lock:
        entry = _cache.get(key)
        if entry is None:
            return None
        stored_at, chunks = entry
        if time.monotonic() - stored_at > ttl:
            _cache.pop(key, None)
            return None
        return list(chunks)


def _cache_set(key: tuple, chunks: list[RetrievedChunk]) -> None:
    ttl = int(settings.RAG_CACHE_TTL_SECONDS)
    if ttl <= 0:
        return

    max_entries = max(1, int(settings.RAG_CACHE_MAX_ENTRIES))
    now = time.monotonic()
    with _cache_lock:
        for stale_key in [k for k, (at, _) in _cache.items() if now - at > ttl]:
            _cache.pop(stale_key, None)
        while len(_cache) >= max_entries:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (now, list(chunks))


def _set_statement_timeout(db, milliseconds: int) -> None:
    try:
        db.execute(text(f"SET LOCAL statement_timeout = {int(milliseconds)}"))
    except Exception:  # noqa: BLE001 - not every session/backend supports SET
        logger.debug("Could not set statement timeout", exc_info=True)


def _row_value(row, key: str, default=None):
    try:
        return row[key]
    except (KeyError, TypeError, IndexError):
        if hasattr(row, "get"):
            return row.get(key, default)
        return default


def _keyword_search(
    db,
    *,
    query: str,
    expanded: str,
    top_k: int,
    min_score: float | None,
    document_id: Any | None,
) -> list[RetrievedChunk]:
    document_clause = ""
    params: dict[str, Any] = {
        "query": query,
        "expanded": expanded,
        "candidate_limit": CANDIDATE_LIMIT,
    }
    if document_id is not None:
        document_clause = " AND c.document_id = :document_id"
        params["document_id"] = document_id

    title_or = title_or_query(expanded)
    if title_or:
        params["title_or"] = title_or
        title_select = (
            ",\n               CASE WHEN to_tsvector('simple', d.title)"
            " @@ to_tsquery('simple', :title_or) THEN 1 ELSE 0 END AS title_hit"
            ",\n               ts_rank_cd(c.content_tsv,"
            " to_tsquery('simple', :title_or)) AS content_or_rank"
        )
        title_where = (
            "\n                OR to_tsvector('simple', d.title)"
            " @@ to_tsquery('simple', :title_or)"
        )
        title_order = "title_hit DESC, content_or_rank DESC, "
    else:
        title_select = ",\n               0 AS title_hit,\n               0.0 AS content_or_rank"
        title_where = ""
        title_order = ""

    sql = text(
        """
        SELECT c.id AS chunk_id,
               c.document_id AS document_id,
               d.title AS title,
               d.category AS category,
               c.content AS content,
               CASE WHEN c.metadata->>'chunk_index' ~ '^[0-9]+$'
                    THEN (c.metadata->>'chunk_index')::int END AS chunk_index,
               ts_rank_cd(c.content_tsv, plainto_tsquery('simple', :query)) AS ts_rank,
               similarity(c.content, :query) AS trgm,
               GREATEST(
                   word_similarity(:query, c.content),
                   word_similarity(:expanded, c.content)
               ) AS word_trgm,
               similarity(d.title, :query) AS title_trgm,
               GREATEST(
                   word_similarity(:query, d.title),
                   word_similarity(:expanded, d.title)
               ) AS title_word_trgm
        """
        + title_select
        + """
        FROM chunks c
        JOIN documents d ON d.id = c.document_id
        WHERE (
                c.content_tsv @@ plainto_tsquery('simple', :query)
                OR c.content % :query
                OR word_similarity(:query, c.content) > 0.35
                OR word_similarity(:expanded, c.content) > 0.35
                OR word_similarity(:query, d.title) > 0.5
                OR word_similarity(:expanded, d.title) > 0.5
        """
        + title_where
        + """
              )
        """
        + _STUDENT_RECORD_FILTER
        + document_clause
        + """
        ORDER BY """
        + title_order
        + """GREATEST(ts_rank_cd(c.content_tsv, plainto_tsquery('simple', :query)),
                          similarity(d.title, :query)) DESC,
                 trgm DESC
        LIMIT :candidate_limit
        """
    )

    _set_statement_timeout(db, STATEMENT_TIMEOUT_MS)
    result = db.execute(sql, params)
    rows = result.mappings().all()

    chunks: list[RetrievedChunk] = []
    for row in rows:
        score = combine_score(
            _row_value(row, "ts_rank", 0.0),
            _row_value(row, "trgm", 0.0),
            _row_value(row, "word_trgm", 0.0),
            _row_value(row, "title_trgm", 0.0),
            _row_value(row, "title_word_trgm", 0.0),
            _row_value(row, "title_hit", 0.0),
            _row_value(row, "content_or_rank", 0.0),
        )
        if min_score is not None and score < min_score:
            continue

        content = str(_row_value(row, "content", "") or "").strip()
        if not content or is_student_record_text(content):
            continue

        chunks.append(
            RetrievedChunk(
                chunk_id=_row_value(row, "chunk_id"),
                document_id=_row_value(row, "document_id"),
                title=str(_row_value(row, "title", "") or ""),
                category=_row_value(row, "category"),
                content=content[:MAX_SNIPPET_CHARS],
                score=score,
                chunk_index=_row_value(row, "chunk_index"),
            )
        )

    boosts = category_boosts(query)
    chunks.sort(
        key=lambda chunk: (
            -_rank_score(query, chunk, boosts),
            -chunk.score,
            str(chunk.chunk_id),
        )
    )
    chunks = _cap_per_document(_merge_adjacent(chunks))
    chunks.sort(
        key=lambda chunk: (
            -_rank_score(query, chunk, boosts),
            -chunk.score,
            str(chunk.chunk_id),
        )
    )
    return chunks[:top_k]


def _vector_search(
    db,
    *,
    query: str,
    top_k: int,
    document_id: Any | None = None,
) -> list[RetrievedChunk]:
    """Optional Track B branch; any failure returns an empty list."""
    if not embeddings.is_enabled():
        return []

    vector = embeddings.embed_text(query)
    if not vector:
        return []

    document_clause = ""
    params: dict[str, Any] = {"candidate_limit": VECTOR_CANDIDATE_LIMIT}
    if document_id is not None:
        document_clause = " AND c.document_id = :document_id"
        params["document_id"] = document_id

    # Nearest-first ordering needs pgvector's distance operator; elsewhere fall
    # back to a deterministic order so LIMIT never returns an arbitrary mix.
    try:
        dialect_name = db.get_bind().dialect.name
    except Exception:  # noqa: BLE001 - fake or partially bound sessions
        dialect_name = ""
    if dialect_name == "postgresql":
        params["query_vec"] = "[" + ",".join(f"{value:.7f}" for value in vector) + "]"
        order_clause = " ORDER BY c.embedding_vec <=> CAST(:query_vec AS vector)"
    else:
        order_clause = " ORDER BY c.created_at DESC, c.id"

    try:
        result = db.execute(
            text(
                """
                SELECT c.id AS chunk_id,
                       c.document_id AS document_id,
                       d.title AS title,
                       d.category AS category,
                       c.content AS content,
                       CASE WHEN c.metadata->>'chunk_index' ~ '^[0-9]+$'
                            THEN (c.metadata->>'chunk_index')::int END
                            AS chunk_index,
                       c.embedding_vec AS embedding_vec
                FROM chunks c
                JOIN documents d ON d.id = c.document_id
                WHERE c.embedding_vec IS NOT NULL
                """
                + _STUDENT_RECORD_FILTER
                + document_clause
                + order_clause
                + """
                LIMIT :candidate_limit
                """
            ),
            params,
        )
        rows = result.mappings().all()
    except Exception:  # noqa: BLE001 - Track B must never break Track A
        logger.debug("Vector search unavailable", exc_info=True)
        return []

    chunks: list[RetrievedChunk] = []
    for row in rows:
        stored = embeddings.parse_vector(_row_value(row, "embedding_vec"))
        if not stored or len(stored) != len(vector):
            continue
        similarity = embeddings.cosine(vector, stored)
        score = round(max(0.0, min(1.0, (similarity + 1.0) / 2.0)), 6)
        content = str(_row_value(row, "content", "") or "")
        if is_student_record_text(content):
            continue
        chunks.append(
            RetrievedChunk(
                chunk_id=_row_value(row, "chunk_id"),
                document_id=_row_value(row, "document_id"),
                title=str(_row_value(row, "title", "") or ""),
                category=_row_value(row, "category"),
                content=content[:MAX_SNIPPET_CHARS],
                score=score,
                chunk_index=_row_value(row, "chunk_index"),
            )
        )

    chunks.sort(key=lambda chunk: (-chunk.score, str(chunk.chunk_id)))
    return chunks[:top_k]


def search(
    db,
    query: str,
    *,
    top_k: int = 4,
    min_score: float | None = None,
    document_id: Any | None = None,
) -> list[RetrievedChunk]:
    """Return the best matching chunks for ``query`` or ``[]`` on any failure."""
    normalized = normalize_query(query)
    if not normalized:
        return []

    top_k = max(1, min(int(top_k), 50))
    expanded = expand_query(normalized)

    cache_key = (normalized, expanded, top_k, min_score, str(document_id))
    cached = _cache_get(cache_key, int(settings.RAG_CACHE_TTL_SECONDS))
    if cached is not None:
        return cached

    if db is None:
        return []

    try:
        chunks = _keyword_search(
            db,
            query=normalized,
            expanded=expanded,
            top_k=top_k,
            min_score=min_score,
            document_id=document_id,
        )
    except Exception:  # noqa: BLE001 - retrieval must never break the webhook
        logger.warning("Keyword retrieval failed; returning no chunks", exc_info=True)
        return []

    chunks = _dedupe_chunks(chunks)
    vector_chunks = _vector_search(
        db, query=normalized, top_k=top_k, document_id=document_id
    )
    if vector_chunks:
        by_id: dict[str, RetrievedChunk] = {str(chunk.chunk_id): chunk for chunk in chunks}
        for chunk in vector_chunks:
            key = str(chunk.chunk_id)
            existing = by_id.get(key)
            if existing is None or chunk.score > existing.score:
                by_id[key] = chunk
        merged = list(by_id.values())
        boosts = category_boosts(normalized)
        merged.sort(
            key=lambda chunk: (
                -_rank_score(normalized, chunk, boosts),
                -chunk.score,
                str(chunk.chunk_id),
            )
        )
        merged = _dedupe_chunks(_cap_per_document(_merge_adjacent(merged)))
        chunks = merged[:top_k]

    _cache_set(cache_key, chunks)
    return chunks
