"""Deterministic text chunking for the RAG knowledge base.

Pure functions only: no I/O, no database, no network. The chunker prefers
paragraph, then sentence, then word boundaries, and hard-splits any oversized
token so every returned chunk is at most ``max_chars`` characters.
"""

from __future__ import annotations

import io
import re

_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+")
_PARAGRAPH_BOUNDARY = re.compile(r"\n\s*\n")


def _hard_split(piece: str, max_chars: int) -> list[str]:
    return [piece[i:i + max_chars] for i in range(0, len(piece), max_chars)]


def _word_split(piece: str, max_chars: int) -> list[str]:
    """Split a long sentence into <=max_chars pieces on word boundaries."""
    pieces: list[str] = []
    buffer = ""
    for word in piece.split():
        if len(word) > max_chars:
            if buffer:
                pieces.append(buffer)
                buffer = ""
            pieces.extend(_hard_split(word, max_chars))
            continue

        candidate = f"{buffer} {word}".strip() if buffer else word
        if len(candidate) <= max_chars:
            buffer = candidate
        else:
            if buffer:
                pieces.append(buffer)
            buffer = word

    if buffer:
        pieces.append(buffer)
    return pieces


def _segments(text: str, max_chars: int):
    """Yield non-empty text segments, each at most ``max_chars`` long."""
    for paragraph in _PARAGRAPH_BOUNDARY.split(text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue

        if len(paragraph) <= max_chars:
            yield paragraph
            continue

        for sentence in _SENTENCE_BOUNDARY.split(paragraph):
            sentence = sentence.strip()
            if not sentence:
                continue
            if len(sentence) <= max_chars:
                yield sentence
            else:
                yield from _word_split(sentence, max_chars)


def _overlap_tail(text: str, overlap: int) -> str:
    """Return the trailing ``overlap`` characters, preferring a word boundary."""
    if overlap <= 0:
        return ""

    start = max(0, len(text) - overlap)
    tail = text[start:]
    if start > 0 and not text[start - 1].isspace():
        boundary = tail.find(" ")
        if boundary != -1:
            tail = tail[boundary + 1:]
    return tail.strip()


def chunk_text(text: str, *, max_chars: int = 800, overlap: int = 120) -> list[str]:
    """Split ``text`` into deterministic, non-empty chunks of ``max_chars`` or less.

    ``overlap`` characters from the end of a chunk are repeated at the start of
    the next chunk when they fit, to preserve context across boundaries.
    """
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")

    if overlap < 0:
        overlap = 0
    overlap = min(overlap, max_chars - 1) if max_chars > 1 else 0

    if not text or not text.strip():
        return []

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    chunks: list[str] = []
    current = ""

    for segment in _segments(normalized, max_chars):
        if not current:
            current = segment
            continue

        candidate = f"{current}\n\n{segment}"
        if len(candidate) <= max_chars:
            current = candidate
            continue

        chunks.append(current.strip())
        tail = _overlap_tail(current, overlap)
        if tail and len(tail) + 2 + len(segment) <= max_chars:
            current = f"{tail}\n\n{segment}"
        else:
            current = segment

    if current.strip():
        chunks.append(current.strip())

    return [chunk for chunk in chunks if chunk]


def extract_pdf_text(data: bytes) -> str:
    """Extract text from PDF bytes using pypdf, guarded so imports stay cheap.

    Raises ``RuntimeError`` when pypdf is unavailable and ``ValueError`` when
    the bytes cannot be parsed. Never executes document content.
    """
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise RuntimeError("pypdf is not installed") from exc

    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
    except Exception as exc:  # noqa: BLE001 - surface as a clean ValueError
        raise ValueError("Could not read this PDF") from exc

    return "\n\n".join(page for page in pages if page).strip()
