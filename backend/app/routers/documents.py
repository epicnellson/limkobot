import logging
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_student, require_admin
from app.models import Chunk, Document, User
from app.schemas.document import DocumentCreate, DocumentOut
from app.schemas.document_request import DocumentRequestCreate, DocumentRequestOut
from app.services import ingest_service, retrieval, stub_data

router = APIRouter(prefix="/documents", tags=["documents"])
logger = logging.getLogger(__name__)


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
    return stub_data.create_document_request(student["phone_number"], payload.doc_type)


@router.get("/status", response_model=list[DocumentRequestOut])
def document_request_status(
    phone_number: str, student: dict = Depends(get_current_student)
) -> list[dict]:
    _ensure_owner(phone_number, student)
    return stub_data.list_document_requests(phone_number)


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
    data = await file.read(ingest_service.MAX_PDF_BYTES + 1)
    if len(data) > ingest_service.MAX_PDF_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File exceeds 10 MB limit",
        )
    try:
        document = ingest_service.ingest_pdf_bytes(
            db,
            data,
            title=title,
            category=category,
            content_type=file.content_type or "",
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    return {
        "doc_id": str(document.id),
        "title": document.title,
        "category": document.category,
        "chunked": document.chunked,
        "embedded": document.chunked,
    }


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(
    document_id: UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Document:
    return _get_document(document_id, db)


@router.delete("/{document_id}", status_code=204)
def delete_document(
    document_id: UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    document = _get_document(document_id, db)
    db.delete(document)
    db.commit()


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
