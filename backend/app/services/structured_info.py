"""Deterministic fee and programme answers extracted from the knowledge base.

No fee amounts or programme names are hardcoded here. The answer is assembled
from the canonical knowledge-base documents at query time, so admin edits and
re-seeds flow through automatically.
"""

from __future__ import annotations

import logging
import re

from app.models import Document

logger = logging.getLogger(__name__)

FEE_CUES = (
    "fee",
    "fees",
    "tuition",
    "cost",
    "price",
    "how much",
    "amount",
    "pay",
    "payment",
    "installment",
    "installment",
)
PROGRAMME_CUES = (
    "programme",
    "programmes",
    "program",
    "programs",
    "course",
    "courses",
    "degree",
    "diploma",
    "certificate",
    "department",
    "departments",
    "faculty",
)
LIST_CUES = (
    "offer",
    "offered",
    "available",
    "list",
    "what",
    "which",
    "department",
    "faculty",
    "other",
    "others",
    "more",
    "rest",
    "else",
    "another",
    "additional",
)

# "Any other programmes?" asks about what is left after a catalogue was shown,
# not about a named programme.
_MORE_PROGRAMME_WORDS = frozenset(
    {"other", "others", "another", "additional", "more", "rest", "else"}
)

# Words that do not identify a specific programme; anything else in a programme
# question is treated as a requested programme name.
_GENERIC_PROGRAMME_WORDS = frozenset(
    {
        "what",
        "which",
        "who",
        "how",
        "do",
        "does",
        "did",
        "is",
        "are",
        "the",
        "and",
        "for",
        "you",
        "your",
        "me",
        "my",
        "our",
        "in",
        "of",
        "to",
        "a",
        "an",
        "there",
        "this",
        "that",
        "any",
        "all",
        "offer",
        "offered",
        "available",
        "list",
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
        "study",
        "studies",
        "school",
        "many",
        "much",
        "more",
        "best",
        "good",
        "options",
        "option",
        "choose",
        "recommend",
        "details",
        "detail",
        "info",
        "information",
        "about",
        "know",
        "want",
        "need",
        "help",
        "please",
        "tell",
        "different",
        "full",
        "entire",
        "complete",
        "whole",
        "various",
        "currently",
        "current",
        "latest",
        "recent",
        "types",
        "type",
        "kinds",
        "kind",
        "limkokwing",
        "limkokwings",
        "university",
        "uni",
        "college",
        "campus",
        "sierra",
        "leone",
        "offers",
        "offering",
        "provide",
        "provides",
        "run",
        "runs",
        "catalogue",
        "catalog",
        "directory",
        "faculties",
        "give",
        "show",
        "find",
        "see",
        "explore",
        "other",
        "others",
        "another",
        "additional",
        "rest",
        "else",
    }
)


def _names_specific_programme(query: str) -> bool:
    words = re.findall(r"[a-z]+", (query or "").lower())
    return any(
        len(word) >= 4 and word not in _GENERIC_PROGRAMME_WORDS for word in words
    )


DOC_TITLES = ("Programme Tuition", "Tuition Fees", "Academic Programmes")

MAX_FEE_LINES = 6
MAX_PROGRAMME_LINES = 30
MAX_LINE_CHARS = 200

_NUMBERED_LINE = re.compile(r"^\s*(?:\d+|[IVX]+)\.\s*")

_DIPLOMA_RE = re.compile(r"\bdiploma\b", re.IGNORECASE)
_DEGREE_RE = re.compile(
    r"\b(?:bachelor|bsc|b\.sc\.?|ba|b\.a\.?|b\s+bus|b\s+comm|"
    r"degree|undergraduate|hons|certificate)\b",
    re.IGNORECASE,
)


def _lines(text: str) -> list[str]:
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def is_fee_query(query: str) -> bool:
    lowered = query.lower()
    return any(cue in lowered for cue in FEE_CUES)


def _is_fee_query(query: str) -> bool:
    return is_fee_query(query)


def _is_programme_query(query: str) -> bool:
    lowered = query.lower()
    return any(cue in lowered for cue in PROGRAMME_CUES) and any(
        cue in lowered for cue in LIST_CUES
    )


def is_programme_query(query: str) -> bool:
    return _is_programme_query(query)


def is_more_programmes_request(query: str) -> bool:
    """True for "any other programmes?" style follow-ups after a list."""
    lowered = (query or "").lower()
    words = re.findall(r"[a-z]+", lowered)
    if not any(word in _MORE_PROGRAMME_WORDS for word in words):
        return False
    if any(cue in lowered for cue in PROGRAMME_CUES):
        return True
    return bool(words) and all(
        word in _GENERIC_PROGRAMME_WORDS or word in _MORE_PROGRAMME_WORDS
        for word in words
    )


def query_level(query: str) -> str | None:
    """Return ``"diploma"`` or ``"degree"`` when the question names a tier."""
    text = query or ""
    wants_diploma = bool(_DIPLOMA_RE.search(text))
    wants_degree = bool(_DEGREE_RE.search(text))
    if wants_diploma and wants_degree:
        return "both"
    if wants_diploma:
        return "diploma"
    if wants_degree:
        return "degree"
    return None


def _load_documents(db, title_fragments: tuple[str, ...]) -> list[Document]:
    if db is None:
        return []
    documents: list[Document] = []
    seen: set = set()
    for fragment in title_fragments:
        rows = db.query(Document).filter(Document.title.ilike(f"%{fragment}%")).all()
        for row in rows:
            key = getattr(row, "id", None) or row.title
            if key in seen:
                continue
            seen.add(key)
            documents.append(row)
    return documents


def _fee_lines(text: str) -> list[str]:
    picked: list[str] = []
    for line in _lines(text):
        lowered = line.lower()
        if "nle" not in lowered:
            continue
        if any(
            marker in lowered
            for marker in (
                "programmes:",
                "application form",
                "verification of results",
                "per semester",
                "per year",
            )
        ):
            picked.append(line)
    return picked


def _programme_title(line: str) -> str:
    """Drop the description some catalogue lines append after the programme name."""
    name = line.split(". ", 1)[0].strip()
    return name.rstrip(".").strip()


def _programme_lines(text: str) -> list[str]:
    picked: list[str] = []
    for line in _lines(text):
        if line.startswith("- "):
            picked.append(_programme_title(line[2:].strip()))
        elif _NUMBERED_LINE.match(line):
            picked.append(
                _programme_title(_NUMBERED_LINE.sub("", line, count=1).strip())
            )
    return picked


def _bullets(lines: list[str], limit: int) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for line in lines:
        normalized = " ".join(line.lower().split())
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        out.append("• " + line[:MAX_LINE_CHARS].strip())
        if len(out) >= limit:
            break
    return out


_LEVEL_DIPLOMA = ("diploma programmes", "diploma tuition")
_LEVEL_DEGREE = ("undergraduate and certificate", "degree tuition")


def _level_markers(programme: str) -> tuple[str, ...] | None:
    text = programme or ""
    if _DIPLOMA_RE.search(text):
        return _LEVEL_DIPLOMA
    if _DEGREE_RE.search(text):
        return _LEVEL_DEGREE
    return None


def _personal_fee(text: str, markers: tuple[str, ...]) -> str | None:
    """Return only the fee tier that matches the requested level."""
    lines = _lines(text)
    for line in lines:
        lowered = line.lower()
        if "nle" not in lowered or "programm" not in lowered:
            continue
        if any(marker in lowered for marker in markers):
            detail = re.split(r"programmes?\s*:\s*", line, maxsplit=1, flags=re.IGNORECASE)[-1]
            return "• " + detail.strip().lstrip("- ").strip()

    picked: list[str] = []
    collecting = False
    for line in lines:
        lowered = line.lower()
        if lowered.endswith("tuition fees"):
            collecting = any(marker in lowered for marker in markers)
            continue
        if not collecting:
            continue
        if "nle" in lowered and (
            "semester" in lowered or "year" in lowered or "installment" in lowered
        ):
            picked.append("• " + line.lstrip("- ").strip())
    return "\n".join(picked) if picked else None


def answer(db, query: str, programme: str | None = None) -> str | None:
    """Return a grounded fee/programme answer or ``None`` to fall back to RAG.

    When ``programme`` is known, a fee answer is narrowed to that programme's
    tier (degree/certificate or diploma) instead of listing every tier.
    """
    if not (query or "").strip():
        return None

    wants_fee = _is_fee_query(query)
    wants_programme = _is_programme_query(query)
    if not wants_fee and not wants_programme:
        return None

    # A question about one named programme is better answered from the source
    # documents (which may name it) than with the whole catalogue, which can be
    # incomplete. Returning None lets the retrieval pipeline answer it.
    if wants_programme and not wants_fee and _names_specific_programme(query):
        return None

    try:
        documents = _load_documents(db, DOC_TITLES)
    except Exception:  # noqa: BLE001 - structured lookup must never break RAG
        logger.exception("Structured lookup query failed for query_chars=%d", len(query))
        return None
    if not documents:
        return None

    texts = [doc.content for doc in documents]

    if wants_fee:
        programme = (programme or "").strip()
        level = query_level(query)
        markers = _level_markers(programme) if programme else None
        # An explicit "diploma fees" / "degree fees" beats the student's own
        # programme tier; a general "my fees" still uses the programme.
        if level == "both":
            markers = ()
        elif level == "diploma":
            markers = _LEVEL_DIPLOMA
        elif level == "degree":
            markers = _LEVEL_DEGREE

        if markers is not None:
            for text in texts:
                detail = _personal_fee(text, markers)
                if not detail:
                    continue
                if programme and level is None:
                    return f"Your fees for {programme}:\n\n{detail}"
                label = (
                    "Diploma programme fees"
                    if level == "diploma"
                    else "Degree and certificate programme fees"
                )
                return f"{label}:\n\n{detail}"

        fallback: list[str] | None = None
        for text in texts:
            bullets = _bullets(_fee_lines(text), MAX_FEE_LINES)
            if len(bullets) >= 2:
                return "Fees and tuition:\n\n" + "\n".join(bullets)
            if bullets and fallback is None:
                fallback = bullets
        if fallback:
            return "Fees and tuition:\n\n" + "\n".join(fallback)
        return None

    for text in texts:
        bullets = _bullets(_programme_lines(text), MAX_PROGRAMME_LINES)
        if bullets:
            return "Programmes we offer:\n\n" + "\n".join(bullets)
    return None
