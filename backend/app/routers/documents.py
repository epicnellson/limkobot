import logging
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_student, require_admin
from app.models import Chunk, Document, User
from app.schemas.document import DocumentCreate, DocumentDetail, DocumentOut, DocumentUpdate
from app.schemas.document_request import DocumentRequestCreate, DocumentRequestOut
from app.schemas.media import MediaAssetOut
from app.services import (
    class_lists,
    ingest_service,
    media_service,
    retrieval,
    student_store,
)

router = APIRouter(prefix="/documents", tags=["documents"])
logger = logging.getLogger(__name__)

ORIGINAL_MIME_TYPES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}


def _get_document(document_id: UUID, db: Session) -> Document:
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Document not found"
        )
    return document


def _ensure_owner(phone_number: str, student: dict) -> None:
    if phone_number != student["phone_number"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only access your own document requests",
        )


@router.post("/request", response_model=DocumentRequestOut, status_code=201)
def request_document(
    payload: DocumentRequestCreate, student: dict = Depends(get_current_student)
) -> dict:
    _ensure_owner(payload.phone_number, student)
    return student_store.create_document_request(
        student["phone_number"], payload.doc_type
    )


@router.get("/status", response_model=list[DocumentRequestOut])
def document_request_status(
    phone_number: str, student: dict = Depends(get_current_student)
) -> list[dict]:
    _ensure_owner(phone_number, student)
    return student_store.list_document_requests(phone_number)


@router.get("", response_model=list[DocumentOut])
def list_documents(
    _admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> list[Document]:
    return db.query(Document).order_by(Document.created_at.desc()).all()


@router.post("", response_model=DocumentOut, status_code=201)
def create_document(
    payload: DocumentCreate,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Document:
    document = Document(
        title=payload.title,
        source_type=payload.source_type,
        source_url=payload.source_url,
        category=payload.category,
        content=payload.content,
        chunked=False,
    )
    db.add(document)
    db.commit()
    db.refresh(document)

    try:
        ingest_service.rechunk_document(db, document)
    except Exception:  # noqa: BLE001 - the document stays valid; rechunk can be retried
        logger.exception("Auto-chunk failed for document %s", document.id)
        db.rollback()
    db.refresh(document)
    return document


@router.get("/search", response_model=list[dict])
def search_knowledge_base(
    q: str,
    limit: int = 5,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    top_k = min(max(limit, 1), 20)
    matches = retrieval.search(db, q, top_k=top_k, min_score=0.0)
    return [
        {
            "chunk_id": str(match.chunk_id),
            "document_id": str(match.document_id),
            "title": match.title,
            "category": match.category,
            "score": round(match.score, 4),
            "content": match.content[:500],
        }
        for match in matches
    ]


@router.post("/pdf", response_model=dict, status_code=201)
async def upload_pdf(
    file: UploadFile = File(...),
    title: str = Form(...),
    category: str | None = Form(default=None),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    max_pdf_bytes = max(
        int(ingest_service.MAX_PDF_BYTES), int(settings.MEDIA_MAX_PDF_BYTES)
    )
    data = await file.read(max_pdf_bytes + 1)
    if len(data) > max_pdf_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="File exceeds the upload size limit",
        )
    try:
        document = ingest_service.ingest_pdf_bytes(
            db,
            data,
            title=title,
            category=category,
            content_type=file.content_type or "",
            max_bytes=max_pdf_bytes,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    # Keep the original bytes in private storage so a student who asks for the
    # document can receive the file itself. Best-effort: failure keeps the text.
    media_service.archive_document_original(
        db,
        document.id,
        data,
        file.filename or f"{document.title}.pdf",
        mime_type="application/pdf",
    )

    return {
        "doc_id": str(document.id),
        "title": document.title,
        "category": document.category,
        "chunked": document.chunked,
        "embedded": document.chunked,
    }


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(
    document_id: UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Document:
    return _get_document(document_id, db)


@router.patch("/{document_id}", response_model=DocumentDetail)
def update_document(
    document_id: UUID,
    payload: DocumentUpdate,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Document:
    document = _get_document(document_id, db)
    fields = payload.model_fields_set
    if not fields:
        return document

    title_before = document.title
    category_before = document.category
    content_before = document.content
    source_url_before = document.source_url

    if "title" in fields:
        title = (payload.title or "").strip()
        if not title:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Title is required",
            )
        if len(title) > 255:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Title must be 255 characters or fewer",
            )
        document.title = title

    if "category" in fields:
        category = (payload.category or "").strip() or None
        if category and len(category) > 50:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Category must be 50 characters or fewer",
            )
        document.category = category

    if "source_url" in fields:
        source_url = (payload.source_url or "").strip() or None
        if source_url and len(source_url) > 500:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Source URL must be 500 characters or fewer",
            )
        document.source_url = source_url

    if "content" in fields:
        content = (payload.content or "").strip()
        if not content:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Content cannot be empty",
            )
        document.content = content

    content_changed = document.content != content_before
    metadata_changed = (
        document.title != title_before or document.category != category_before
    )
    source_url_changed = document.source_url != source_url_before
    if content_changed:
        document.chunked = False

    db.commit()
    db.refresh(document)

    if content_changed:
        try:
            ingest_service.rechunk_document(db, document)
        except Exception:  # noqa: BLE001 - the edit stays saved; rechunk can be retried
            logger.exception("Auto-chunk failed for document %s", document.id)
            db.rollback()
    elif metadata_changed:
        chunks = (
            db.query(Chunk)
            .filter(Chunk.document_id == document.id)
            .order_by(Chunk.created_at)
            .all()
        )
        for index, chunk in enumerate(chunks):
            chunk.metadata_ = ingest_service._chunk_metadata(document, index)
        db.commit()
        ingest_service.invalidate_knowledge_caches()
    elif source_url_changed:
        ingest_service.invalidate_knowledge_caches()

    db.refresh(document)
    return document


@router.delete("/{document_id}", status_code=204)
def delete_document(
    document_id: UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    document = _get_document(document_id, db)
    media_service.delete_document_media(db, document.id)
    db.delete(document)
    db.commit()
    ingest_service.invalidate_knowledge_caches()


@router.post("/{document_id}/rechunk", response_model=dict)
def rechunk_document(
    document_id: UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    document = _get_document(document_id, db)
    count = ingest_service.rechunk_document(db, document)
    db.refresh(document)
    return {
        "document_id": str(document.id),
        "chunks": count,
        "chunked": document.chunked,
    }


@router.get("/{document_id}/original", response_model=list[MediaAssetOut])
def list_document_original(
    document_id: UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list:
    document = _get_document(document_id, db)
    return media_service.assets_for_owner(
        db, media_service.OWNER_DOCUMENT, str(document.id), only_public=False
    )


@router.put("/{document_id}/original", response_model=MediaAssetOut)
async def upload_document_original(
    document_id: UUID,
    file: UploadFile = File(...),
    attachable: bool = Form(default=True),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    document = _get_document(document_id, db)
    filename = (file.filename or "").strip()
    mime_type = ORIGINAL_MIME_TYPES.get(Path(filename).suffix.lower())
    if not mime_type:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Unsupported file type. Use PDF, JPG or PNG.",
        )
    max_upload = max(
        int(settings.MEDIA_MAX_IMAGE_BYTES), int(settings.MEDIA_MAX_PDF_BYTES)
    )
    content = await file.read(max_upload + 1)
    send_original = bool(attachable) and not class_lists.looks_like_student_record_name(
        document.title, filename
    )
    try:
        asset = await run_in_threadpool(
            media_service.upload_bytes,
            media_service.OWNER_DOCUMENT,
            str(document.id),
            content,
            mime_type,
            filename,
            attachable=send_original,
            visibility=media_service.VISIBILITY_STUDENT,
            db=db,
        )
    except media_service.MediaNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Media storage is not configured.",
        ) from exc
    except media_service.MediaValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except media_service.MediaError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Media upload failed. Please try again.",
        ) from exc

    if bool(getattr(asset, "attachable", False)) != send_original:
        asset.attachable = send_original
        db.commit()
        db.refresh(asset)

    for existing in media_service.assets_for_owner(
        db, media_service.OWNER_DOCUMENT, str(document.id), only_public=False
    ):
        if getattr(existing, "id", None) == getattr(asset, "id", None):
            continue
        media_service.delete_asset(existing, db)
    return asset


@router.delete("/{document_id}/original", response_model=dict)
def delete_document_original(
    document_id: UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    document = _get_document(document_id, db)
    removed = media_service.delete_document_media(db, document.id)
    return {"removed": removed}


@router.get("/{document_id}/chunks", response_model=list[dict])
def list_chunks(
    document_id: UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    _get_document(document_id, db)
    chunks = (
        db.query(Chunk).filter(Chunk.document_id == document_id).order_by(Chunk.created_at).all()
    )
    return [
        {
            "id": str(chunk.id),
            "document_id": str(chunk.document_id),
            "content": chunk.content,
            "created_at": chunk.created_at.isoformat(),
        }
        for chunk in chunks
    ]
