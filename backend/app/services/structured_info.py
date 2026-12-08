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
LIST_CUES = ("offer", "offered", "available", "list", "what", "which", "department", "faculty")

DOC_TITLES = ("Programme Tuition", "Tuition Fees", "Academic Programmes")

MAX_FEE_LINES = 6
MAX_PROGRAMME_LINES = 30
MAX_LINE_CHARS = 200

_NUMBERED_LINE = re.compile(r"^\s*(?:\d+|[IVX]+)\.\s*")


def _lines(text: str) -> list[str]:
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def _is_fee_query(query: str) -> bool:
    lowered = query.lower()
    return any(cue in lowered for cue in FEE_CUES)


def _is_programme_query(query: str) -> bool:
    lowered = query.lower()
    return any(cue in lowered for cue in PROGRAMME_CUES) and any(
        cue in lowered for cue in LIST_CUES
    )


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


def _programme_lines(text: str) -> list[str]:
    picked: list[str] = []
    for line in _lines(text):
        if line.startswith("- "):
            picked.append(line[2:].strip())
        elif _NUMBERED_LINE.match(line):
            picked.append(_NUMBERED_LINE.sub("", line, count=1).strip())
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


def answer(db, query: str) -> str | None:
    """Return a grounded fee/programme answer or ``None`` to fall back to RAG."""
    if not (query or "").strip():
        return None

    wants_fee = _is_fee_query(query)
    wants_programme = _is_programme_query(query)
    if not wants_fee and not wants_programme:
        return None

    try:
        documents = _load_documents(db, DOC_TITLES)
    except Exception:  # noqa: BLE001 - structured lookup must never break RAG
        logger.exception("Structured lookup query failed for query=%r", query)
        return None
    if not documents:
        return None

    texts = [doc.content for doc in documents]

    if wants_fee:
        fallback: list[str] | None = None
        for text in texts:
            bullets = _bullets(_fee_lines(text), MAX_FEE_LINES)
            if len(bullets) >= 2:
                return (
                    "Fees and tuition (from the knowledge base):\n\n"
                    + "\n".join(bullets)
                )
            if bullets and fallback is None:
                fallback = bullets
        if fallback:
            return (
                "Fees and tuition (from the knowledge base):\n\n"
                + "\n".join(fallback)
            )
        return None

    for text in texts:
        bullets = _bullets(_programme_lines(text), MAX_PROGRAMME_LINES)
        if bullets:
            return (
                "Programmes we offer (from the knowledge base):\n\n"
                + "\n".join(bullets)
            )
    return None
