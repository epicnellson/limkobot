from datetime import timezone
from io import BytesIO
import logging
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import func
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.database import get_db
from app.dependencies import require_admin
from app.models import (
    Conversation,
    ConversationLog,
    Document,
    Feedback,
    MediaAsset,
    Message,
    SentimentFlag,
    User,
)
from app.schemas.auth import UserOut
from app.schemas.media import MediaAssetOut, MediaAssetUpdate
from app.schemas.menu import MenuItemUpdate
from app.schemas.sentiment import SentimentFlagOut
from app.services import (
    class_lists,
    faculty_import,
    faculty_service,
    finance_import,
    identity_import,
    ingest_service,
    llm_service,
    media_service,
    menu_service,
    voice_service,
)

router = APIRouter(prefix="/admin", tags=["admin"])
logger = logging.getLogger(__name__)

ALLOWED_ROLES = ("student", "admin")
ALLOWED_EXTENSIONS = {
    ".pdf",
    ".txt",
    ".md",
    ".markdown",
    ".html",
    ".htm",
    ".jpg",
    ".jpeg",
    ".png",
}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
IMAGE_MIME_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


async def _extract_text(filename: str, content: bytes) -> tuple[str, str]:
    """Return (source_type, text) for a supported knowledge-base file."""
    suffix = Path(filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Unsupported file type. Use PDF, TXT, MD, HTML, JPG or PNG.",
        )

    source_type = suffix.lstrip(".")
    if source_type == "htm":
        source_type = "html"
    elif source_type == "markdown":
        source_type = "md"

    if suffix in IMAGE_EXTENSIONS:
        source_type = "image"
        if len(content) > llm_service.MAX_IMAGE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Image exceeds the 8 MB limit. Upload a smaller image.",
            )
        text = await run_in_threadpool(
            llm_service.extract_image_text,
            content,
            IMAGE_MIME_TYPES[suffix],
        )
        if not text:
            logger.warning(
                "Image transcription returned no text filename=%s bytes=%d",
                filename,
                len(content),
            )
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="No readable text found in this image. "
                "Upload a clearer photo or a PDF.",
            )
        return source_type, text.strip()

    if source_type == "pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:  # pragma: no cover - dependency is pinned
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="PDF extraction is not available on this server.",
            ) from exc

        try:
            reader = PdfReader(BytesIO(content))
            text = "\n\n".join(
                (page.extract_text() or "").strip() for page in reader.pages
            ).strip()
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Could not read this PDF.",
            ) from exc
    else:
        text = content.decode("utf-8", errors="replace").strip()

    if not text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="No readable text found in this file.",
        )

    return source_type, text


def _original_mime_type(filename: str) -> str | None:
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".pdf":
        return "application/pdf"
    return IMAGE_MIME_TYPES.get(suffix)


def _archive_original(
    db,
    document,
    filename: str,
    content: bytes,
    *,
    attachable: bool = True,
) -> None:
    """Keep the uploaded PDF/image bytes so the bot can send them back."""
    mime_type = _original_mime_type(filename)
    if not mime_type or not content:
        return
    try:
        media_service.archive_document_original(
            db,
            document.id,
            content,
            filename,
            mime_type=mime_type,
            attachable=attachable,
        )
    except Exception:  # noqa: BLE001 - archiving must not fail ingestion
        logger.exception("Failed to archive original for document %s", document.id)


@router.get("/dashboard/stats", response_model=dict)
def dashboard_stats(
    _admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> dict:
    return {
        "users": db.query(func.count(User.id)).scalar() or 0,
        "conversations": db.query(func.count(Conversation.id)).scalar() or 0,
        "messages": db.query(func.count(Message.id)).scalar() or 0,
        "documents": db.query(func.count(Document.id)).scalar() or 0,
    }


@router.get("/users", response_model=list[UserOut])
def list_users(
    _admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> list[User]:
    return db.query(User).order_by(User.created_at.desc()).all()


@router.patch("/users/{user_id}/role", response_model=UserOut)
def set_user_role(
    user_id: UUID,
    role: str,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> User:
    if role not in ALLOWED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="role must be 'student' or 'admin'",
        )
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    if role != "admin" and user.id == _admin.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You cannot remove your own admin role",
        )
    if user.role == "admin" and role != "admin":
        admins = db.query(func.count(User.id)).filter(User.role == "admin").scalar() or 0
        if admins <= 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot demote the last remaining admin",
            )
    user.role = role
    db.commit()
    db.refresh(user)
    return user


@router.get("/conversations", response_model=list[dict])
def list_all_conversations(
    _admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> list[dict]:
    rows = db.query(Conversation).order_by(Conversation.started_at.desc()).all()
    return [
        {
            "id": str(conversation.id),
            "user_id": str(conversation.user_id),
            "channel": conversation.channel,
            "status": conversation.status,
            "started_at": conversation.started_at.isoformat(),
        }
        for conversation in rows
    ]


@router.get("/analytics/messages", response_model=dict)
def message_analytics(
    _admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> dict:
    rows = (
        db.query(Message.sender, func.count(Message.id))
        .group_by(Message.sender)
        .all()
    )
    return {"by_sender": {sender: count for sender, count in rows}}


@router.post("/knowledge-base", response_model=dict, status_code=201)
async def upload_knowledge_base(
    file: UploadFile = File(...),
    title: str = Form(...),
    category: str | None = Form(default=None),
    attachable: bool = Form(default=True),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="File exceeds 10 MB limit",
        )

    clean_title = title.strip()
    if not clean_title:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Title is required",
        )
    if len(clean_title) > 255:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Title must be 255 characters or fewer",
        )

    clean_category = category.strip() if category else None
    if clean_category and len(clean_category) > 50:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Category must be 50 characters or fewer",
        )

    source_type, text = await _extract_text(file.filename or "", content)

    text, detected, applied = class_lists.enrich(
        text, hint=f"{clean_title} {file.filename or ''}"
    )
    if applied and not clean_category:
        clean_category = "Academics"

    document = Document(
        title=clean_title,
        source_type=source_type,
        category=clean_category,
        content=text,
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
        except Exception:  # noqa: BLE001 - alias harvest must not break upload
            db.rollback()
            logger.exception("Alias harvest failed for document %s", document.id)

    chunks = 0
    try:
        chunks = ingest_service.rechunk_document(db, document)
    except Exception:  # noqa: BLE001 - upload stays valid; rechunk can be retried
        logger.exception("Auto-chunk failed for document %s", document.id)
        db.rollback()
    db.refresh(document)
    send_original = bool(attachable) and not class_lists.looks_like_student_record_name(
        clean_title, file.filename
    )
    _archive_original(
        db, document, file.filename or "", content, attachable=send_original
    )

    return {
        "doc_id": str(document.id),
        "title": document.title,
        "category": document.category,
        "embedded": document.chunked,
        "chunks": chunks,
        "attachable": send_original,
        "detected": detected.as_dict() if applied else None,
        "updated_at": (
            document.updated_at.isoformat() if document.updated_at else None
        ),
    }


@router.get("/flags", response_model=list[SentimentFlagOut])
def list_sentiment_flags(
    resolved: bool | None = None,
    severity: str | None = None,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    query = db.query(SentimentFlag, ConversationLog).outerjoin(
        ConversationLog, SentimentFlag.log_id == ConversationLog.log_id
    )
    if resolved is not None:
        query = query.filter(SentimentFlag.resolved == resolved)
    if severity is not None:
        query = query.filter(SentimentFlag.severity == severity)

    rows = query.order_by(ConversationLog.timestamp.desc().nullslast()).all()
    flags = []
    for flag, log in rows:
        timestamp = log.timestamp if log else None
        if timestamp is not None and timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        flags.append(
            {
                "flag_id": str(flag.flag_id),
                "log_id": str(flag.log_id) if flag.log_id else None,
                "severity": flag.severity,
                "reviewed_by": str(flag.reviewed_by) if flag.reviewed_by else None,
                "resolved": bool(flag.resolved),
                "message_text": log.message_text if log else None,
                "timestamp": timestamp,
            }
        )
    return flags


@router.get("/diagnostics/voice", response_model=dict)
def voice_diagnostics(_admin: User = Depends(require_admin)) -> dict:
    return voice_service.diagnostics()


@router.post("/diagnostics/voice/warm", response_model=dict)
def warm_krio_voice(_admin: User = Depends(require_admin)) -> dict:
    """Load the local Krio model and run one silent decode, reporting timing."""
    return voice_service.warm_krio()


@router.post("/registered-phones/import", response_model=dict)
async def import_registered_phones(
    file: UploadFile = File(...),
    dry_run: bool = Form(default=True),
    id_column: str | None = Form(default=None),
    phone_column: str | None = Form(default=None),
    name_column: str | None = Form(default=None),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    content = await file.read(identity_import.MAX_IMPORT_BYTES + 1)
    if len(content) > identity_import.MAX_IMPORT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Roster file is larger than 2 MB.",
        )
    mapping = {
        "id": (id_column or "").strip() or None,
        "phone": (phone_column or "").strip() or None,
        "name": (name_column or "").strip() or None,
    }
    try:
        return await run_in_threadpool(
            identity_import.run_import,
            db,
            content,
            dry_run=dry_run,
            filename=file.filename or "",
            imported_by=getattr(_admin, "id", None),
            mapping=mapping,
        )
    except identity_import.ImportFormatError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.get("/registered-phones/imports", response_model=list[dict])
def list_registered_phone_imports(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    return identity_import.recent_imports(db)


@router.get("/menu", response_model=list[dict])
def list_menu_items(
    _admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> list[dict]:
    return menu_service.admin_items(db)


@router.put("/menu", response_model=list[dict])
def update_menu_items(
    updates: list[MenuItemUpdate],
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    try:
        menu_service.update_items(
            [update.model_dump(exclude_unset=True) for update in updates], db
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return menu_service.admin_items(db)


@router.get("/faculty", response_model=dict)
def list_faculty_departments(
    _admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> dict:
    return {"departments": faculty_service.load_departments(db)}


@router.post("/faculty/import", response_model=dict)
async def import_faculty_directory(
    file: UploadFile = File(...),
    dry_run: bool = Form(default=True),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    content = await file.read(faculty_import.MAX_IMPORT_BYTES + 1)
    if len(content) > faculty_import.MAX_IMPORT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Faculty file is larger than 2 MB.",
        )
    try:
        return await run_in_threadpool(
            faculty_import.run_import, db, content, dry_run=dry_run
        )
    except faculty_import.ImportFormatError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.post("/finance/import", response_model=dict)
async def import_finance_records(
    file: UploadFile = File(...),
    dry_run: bool = Form(default=True),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    content = await file.read(finance_import.MAX_IMPORT_BYTES + 1)
    if len(content) > finance_import.MAX_IMPORT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Finance file is larger than 2 MB.",
        )
    try:
        result = await run_in_threadpool(
            finance_import.run_import, db, content, dry_run=dry_run
        )
    except finance_import.ImportFormatError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    logger.info(
        "finance import dry_run=%s rows=%s created=%s updated=%s errors=%s",
        result["dry_run"],
        result["rows"],
        result["created"],
        result["updated"],
        len(result["errors"]),
    )
    return result


@router.get("/analytics/feedback", response_model=dict)
def feedback_analytics(
    _admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> dict:
    rows = (
        db.query(Feedback.rating, func.count(Feedback.id))
        .group_by(Feedback.rating)
        .all()
    )
    return {"by_rating": {str(rating): count for rating, count in rows}}


MEDIA_OWNER_TYPES = (
    media_service.OWNER_MENU_ITEM,
    media_service.OWNER_DOCUMENT,
)
MEDIA_VISIBILITIES = (
    media_service.VISIBILITY_STUDENT,
    media_service.VISIBILITY_INTERNAL,
)


def _get_media(db: Session, media_id: UUID) -> MediaAsset:
    asset = db.get(MediaAsset, media_id)
    if asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Media not found"
        )
    return asset


def _validate_media_owner(owner_type: str, owner_id: str) -> tuple[str, str]:
    owner_type = (owner_type or "").strip()
    owner_id = (owner_id or "").strip()
    if owner_type not in MEDIA_OWNER_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="owner_type must be menu_item or document.",
        )
    if not owner_id or len(owner_id) > 120:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="owner_id is required and must be at most 120 characters.",
        )
    return owner_type, owner_id


@router.post(
    "/media", response_model=MediaAssetOut, status_code=status.HTTP_201_CREATED
)
async def upload_media(
    file: UploadFile = File(...),
    owner_type: str = Form(...),
    owner_id: str = Form(...),
    attachable: bool = Form(default=True),
    visibility: str = Form(default=media_service.VISIBILITY_STUDENT),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> MediaAsset:
    owner_type, owner_id = _validate_media_owner(owner_type, owner_id)
    if visibility not in MEDIA_VISIBILITIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="visibility must be student or internal.",
        )
    filename = (file.filename or "").strip()
    mime_type = (file.content_type or "").strip() or media_service.guess_mime_type(
        filename
    )
    max_upload = max(
        int(settings.MEDIA_MAX_IMAGE_BYTES), int(settings.MEDIA_MAX_PDF_BYTES)
    )
    content = await file.read(max_upload + 1)
    try:
        asset = await run_in_threadpool(
            media_service.upload_bytes,
            owner_type,
            owner_id,
            content,
            mime_type,
            filename,
            attachable=attachable,
            visibility=visibility,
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
    return asset


@router.get("/media", response_model=list[MediaAssetOut])
def list_media(
    owner_type: str | None = None,
    owner_id: str | None = None,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[MediaAsset]:
    query = db.query(MediaAsset)
    if owner_type:
        query = query.filter(MediaAsset.owner_type == owner_type.strip())
    if owner_id:
        query = query.filter(MediaAsset.owner_id == owner_id.strip())
    return list(
        query.order_by(MediaAsset.created_at.asc(), MediaAsset.id.asc()).all()
    )


@router.get("/media/{media_id}", response_model=MediaAssetOut)
def get_media(
    media_id: UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> MediaAsset:
    return _get_media(db, media_id)


@router.patch("/media/{media_id}", response_model=MediaAssetOut)
def update_media(
    media_id: UUID,
    payload: MediaAssetUpdate,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> MediaAsset:
    asset = _get_media(db, media_id)
    changes = payload.model_dump(exclude_unset=True)
    if "visibility" in changes and changes["visibility"] not in MEDIA_VISIBILITIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="visibility must be student or internal.",
        )
    if "attachable" in changes and changes["attachable"] is not None:
        asset.attachable = bool(changes["attachable"])
    if "visibility" in changes and changes["visibility"] is not None:
        asset.visibility = changes["visibility"]
    db.commit()
    db.refresh(asset)
    return asset


@router.delete("/media/{media_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_media(
    media_id: UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    asset = _get_media(db, media_id)
    media_service.delete_asset(asset, db)
