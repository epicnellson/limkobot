"""Knowledge-base ingestion: chunk documents and extract uploaded PDFs.

All helpers are idempotent for unchanged content and never execute document
content. PDF extraction is guarded so importing this module does not require
pypdf at import time.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text

from app.models import Chunk, Document
from app.services import class_lists, embeddings
from app.services.chunking import chunk_text, extract_pdf_text

logger = logging.getLogger(__name__)

MAX_PDF_BYTES = 10 * 1024 * 1024
ALLOWED_PDF_MIME_TYPES = {"application/pdf", "application/x-pdf", ""}


def _chunk_metadata(document: Document, index: int) -> dict[str, Any]:
    return {
        "document_id": str(document.id),
        "title": document.title,
        "category": document.category,
        "chunk_index": index,
    }


def _invalidate_knowledge_caches() -> None:
    from app.services import answer_cache, retrieval

    retrieval.clear_cache()
    answer_cache.clear()


def rechunk_document(db, document: Document) -> int:
    """Replace a document's chunks with a fresh deterministic chunk set.

    Student records (attendance sheets and class lists) are deliberately not
    indexed: they stay available to the structured lookups through
    ``Document.content`` but can never be retrieved into an LLM answer.
    """
    db.query(Chunk).filter(Chunk.document_id == document.id).delete(
        synchronize_session=False
    )

    if class_lists.is_student_record(document.content, title=document.title):
        document.chunked = False
        db.commit()
        _invalidate_knowledge_caches()
        logger.info(
            "Skipped retrieval indexing for student-record document %s", document.id
        )
        return 0

    pieces = chunk_text(document.content or "")
    chunks: list[Chunk] = []
    for index, content in enumerate(pieces):
        chunk = Chunk(
            document_id=document.id,
            content=content,
            metadata_=_chunk_metadata(document, index),
        )
        db.add(chunk)
        chunks.append(chunk)

    document.chunked = True
    db.commit()

    if chunks and embeddings.is_enabled():
        _store_embeddings(db, chunks)

    # Knowledge changed: drop the in-memory retrieval cache and the durable
    # answer cache so old answers are not served for up to a week.
    _invalidate_knowledge_caches()

    return len(pieces)


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{value:.8f}" for value in vector) + "]"


def _store_embeddings(db, chunks: list[Chunk]) -> None:
    """Best-effort Track B indexing; never breaks the chunk commit."""
    try:
        vectors = embeddings.embed_texts([chunk.content for chunk in chunks])
        if not vectors:
            return
        for chunk, vector in zip(chunks, vectors):
            if chunk.id is None:
                continue
            db.execute(
                text(
                    "UPDATE chunks SET embedding_vec = CAST(:vec AS vector) "
                    "WHERE id = :chunk_id"
                ),
                {"vec": _vector_literal(vector), "chunk_id": chunk.id},
            )
        db.commit()
    except Exception:  # noqa: BLE001 - Track B is optional
        db.rollback()
        logger.exception("Could not store embeddings for document chunks")


def ingest_pdf_bytes(
    db,
    data: bytes,
    *,
    title: str,
    category: str | None = None,
    source_url: str | None = None,
    content_type: str = "application/pdf",
    max_bytes: int = MAX_PDF_BYTES,
    rechunk: bool = True,
) -> Document:
    """Create a ``Document`` from uploaded PDF bytes.

    Raises ``ValueError`` for oversized uploads, unsupported MIME types, blank
    titles, or PDFs with no extractable text.
    """
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("Title is required")
    if len(clean_title) > 255:
        raise ValueError("Title must be 255 characters or fewer")

    clean_category = (category or "").strip() or None
    if clean_category and len(clean_category) > 50:
        raise ValueError("Category must be 50 characters or fewer")

    mime = (content_type or "").split(";")[0].strip().lower()
    if mime not in ALLOWED_PDF_MIME_TYPES:
        raise ValueError("Unsupported file type. Upload a PDF.")

    if len(data) > max_bytes:
        raise ValueError("File exceeds the upload size limit")
    if not data:
        raise ValueError("Empty upload")

    text_content = extract_pdf_text(data)
    if not text_content:
        raise ValueError("No readable text found in this PDF")

    text_content, _, applied = class_lists.enrich(text_content, hint=clean_title)
    if applied and not clean_category:
        clean_category = "Academics"

    document = Document(
        title=clean_title,
        source_type="pdf",
        source_url=source_url,
        category=clean_category,
        content=text_content,
        chunked=False,
    )
    db.add(document)
    db.commit()
    db.refresh(document)

    if document.category == "Academics":
        try:
            from app.services.programme_aliases import ensure_document_aliases

            if ensure_document_aliases(db, document):
                db.commit()
        except Exception:  # noqa: BLE001 - alias harvest must not break ingest
            db.rollback()
            logger.exception("Alias harvest failed for document %s", document.id)

    if rechunk:
        rechunk_document(db, document)
        db.refresh(document)

    return document
