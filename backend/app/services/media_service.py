"""Private media storage and WhatsApp attachment delivery (Part C1).

Files live in a private Supabase Storage bucket. Uploads are addressed by a
content hash so re-uploading the same bytes is a no-op. Delivery is best-effort:
the text answer has already been sent when an attachment is attempted, so a
storage or Graph API failure only logs and falls back to text.
"""

from __future__ import annotations

import hashlib
import logging
import mimetypes
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath
from typing import Any, Iterable
from urllib.parse import quote

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

IMAGE_MIME_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
DOCUMENT_MIME_TYPES = frozenset({"application/pdf"})
ALLOWED_MIME_TYPES = IMAGE_MIME_TYPES | DOCUMENT_MIME_TYPES

OWNER_MENU_ITEM = "menu_item"
OWNER_DOCUMENT = "document"

VISIBILITY_STUDENT = "student"
VISIBILITY_INTERNAL = "internal"

_STORAGE_TIMEOUT_SECONDS = 20.0


class MediaError(Exception):
    """Base class for media failures that are safe to surface to callers."""


class MediaNotConfigured(MediaError):
    """Supabase Storage credentials are missing."""


class MediaValidationError(MediaError):
    """A file is unsupported, too large, or empty."""


def is_configured() -> bool:
    return bool(
        getattr(settings, "SUPABASE_URL", "")
        and getattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "")
    )


def reset_client() -> None:
    """Kept for callers that reset state between tests or credential changes."""


def _storage_headers(api_key: str) -> dict[str, str]:
    """Build Storage headers for both legacy JWT and new sb_secret_ keys."""
    headers = {"apikey": api_key}
    if api_key.startswith("eyJ") and api_key.count(".") == 2:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


class _StorageBucket:
    """Minimal Supabase Storage REST client with API-key-aware auth headers."""

    def __init__(self, base_url: str, api_key: str, bucket: str) -> None:
        self._base = base_url.rstrip("/") + "/storage/v1"
        self._api_key = api_key
        self._headers = _storage_headers(api_key)
        self._bucket = bucket

    def _detail(self, response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            detail = response.text or ""
        else:
            if isinstance(payload, dict):
                parts = (
                    payload.get("message"),
                    payload.get("error"),
                    payload.get("code") or payload.get("statusCode"),
                )
                detail = " ".join(str(part) for part in parts if part)
            else:
                detail = response.text or ""
        detail = " ".join(detail.split())[:300]
        return detail.replace(self._api_key, "[redacted]") if self._api_key else detail

    def _request(self, method: str, path: str, action: str, **kwargs) -> httpx.Response:
        url = f"{self._base}/{path}"
        headers = {**self._headers, **kwargs.pop("headers", {})}
        try:
            response = httpx.request(
                method,
                url,
                headers=headers,
                timeout=_STORAGE_TIMEOUT_SECONDS,
                **kwargs,
            )
        except httpx.HTTPError as exc:
            logger.error("Supabase Storage %s request failed: %s", action, exc)
            raise MediaError(f"Storage {action} request failed") from exc
        if response.is_error:
            detail = self._detail(response) or "empty response body"
            logger.error(
                "Supabase Storage %s failed (HTTP %s): %s",
                action,
                response.status_code,
                detail,
            )
            raise MediaError(f"Storage {action} failed (HTTP {response.status_code})")
        return response

    def upload(self, path: str, data: bytes, options: dict | None = None):
        opts = dict(options or {})
        headers = {}
        if opts.get("upsert"):
            headers["x-upsert"] = str(opts["upsert"])
        if opts.get("cache-control"):
            headers["cache-control"] = f"max-age={opts['cache-control']}"
        content_type = opts.get("content-type", "text/plain;charset=UTF-8")
        filename = PurePosixPath(path).name
        encoded = quote(path, safe="/")
        response = self._request(
            "POST",
            f"object/{self._bucket}/{encoded}",
            "upload",
            headers=headers,
            files={"file": (filename, data, content_type)},
        )
        try:
            return response.json()
        except ValueError:
            return {"path": path}

    def download(self, path: str) -> bytes:
        encoded = quote(path, safe="/")
        response = self._request(
            "GET", f"object/{self._bucket}/{encoded}", "download"
        )
        return response.content

    def remove(self, paths: list[str]):
        response = self._request(
            "DELETE",
            f"object/{self._bucket}",
            "delete",
            json={"prefixes": paths},
        )
        try:
            return response.json()
        except ValueError:
            return []


def _bucket():
    if not is_configured():
        raise MediaNotConfigured("Supabase Storage is not configured")
    return _StorageBucket(
        settings.SUPABASE_URL,
        settings.SUPABASE_SERVICE_ROLE_KEY,
        settings.SUPABASE_STORAGE_BUCKET,
    )


def kind_for_mime(mime_type: str) -> str:
    mime = (mime_type or "").split(";", 1)[0].strip().lower()
    if mime in IMAGE_MIME_TYPES:
        return "image"
    if mime in DOCUMENT_MIME_TYPES:
        return "document"
    raise MediaValidationError(f"Unsupported media type: {mime_type or 'unknown'}")


def max_bytes(kind: str) -> int:
    if kind == "image":
        return int(settings.MEDIA_MAX_IMAGE_BYTES)
    return int(settings.MEDIA_MAX_PDF_BYTES)


def validate_upload(
    filename: str, mime_type: str, size_bytes: int
) -> tuple[str, str]:
    """Return (kind, normalised mime) or raise MediaValidationError."""
    if not size_bytes or size_bytes < 0:
        raise MediaValidationError("The file is empty")
    kind = kind_for_mime(mime_type)
    if size_bytes > max_bytes(kind):
        limit_mb = max_bytes(kind) // (1024 * 1024)
        raise MediaValidationError(f"The file is larger than {limit_mb} MB")
    if not (filename or "").strip():
        raise MediaValidationError("A filename is required")
    normalised = (mime_type or "").split(";", 1)[0].strip().lower()
    return kind, normalised


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def storage_path(owner_type: str, owner_id: str, digest: str, filename: str) -> str:
    suffix = PurePosixPath(filename or "").suffix.lower()
    return f"{owner_type}/{owner_id}/{digest}{suffix}"


def find_existing(db, owner_type: str, owner_id: str, digest: str):
    from app.models.media_asset import MediaAsset

    if db is None:
        return None
    try:
        return (
            db.query(MediaAsset)
            .filter(
                MediaAsset.owner_type == owner_type,
                MediaAsset.owner_id == owner_id,
                MediaAsset.sha256 == digest,
            )
            .first()
        )
    except Exception:  # noqa: BLE001 - dedup is an optimisation
        logger.exception("Media dedup lookup failed for %s/%s", owner_type, owner_id)
        return None


def upload_bytes(
    owner_type: str,
    owner_id: str,
    data: bytes,
    mime_type: str,
    filename: str,
    *,
    attachable: bool = True,
    visibility: str = VISIBILITY_STUDENT,
    db=None,
):
    """Upload bytes and persist a MediaAsset, reusing an identical owner file."""
    kind, normalised = validate_upload(filename, mime_type, len(data or b""))
    digest = sha256_bytes(data)
    existing = find_existing(db, owner_type, owner_id, digest)
    if existing is not None:
        return existing

    path = storage_path(owner_type, owner_id, digest, filename)
    try:
        _bucket().upload(
            path,
            data,
            {"content-type": normalised, "upsert": "true"},
        )
    except MediaNotConfigured:
        raise
    except Exception as exc:  # noqa: BLE001 - surface a typed failure
        logger.exception("Media upload failed for %s", path)
        raise MediaError("Media upload failed") from exc

    from app.models.media_asset import MediaAsset

    asset = MediaAsset(
        owner_type=owner_type,
        owner_id=owner_id,
        kind=kind,
        storage_path=path,
        mime_type=normalised,
        filename=filename,
        size_bytes=len(data),
        sha256=digest,
        attachable=bool(attachable),
        visibility=visibility,
    )
    if db is not None:
        db.add(asset)
        db.commit()
        db.refresh(asset)
    return asset


def download_bytes(asset) -> bytes:
    path = getattr(asset, "storage_path", "")
    if not path:
        raise MediaError("Media asset has no storage path")
    try:
        payload = _bucket().download(path)
    except MediaNotConfigured:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("Media download failed for %s", path)
        raise MediaError("Media download failed") from exc
    if not payload:
        raise MediaError("Media object is empty")
    return payload


def delete_asset(asset, db=None) -> None:
    """Remove the stored object and its row; never raises for a missing object."""
    path = getattr(asset, "storage_path", "")
    if path:
        try:
            _bucket().remove([path])
        except MediaNotConfigured:
            logger.warning("Supabase Storage unconfigured; orphaned object %s", path)
        except Exception:  # noqa: BLE001 - row cleanup still proceeds
            logger.exception("Failed to remove media object %s", path)
    if db is not None:
        db.delete(asset)
        db.commit()


def assets_for_owner(
    db,
    owner_type: str,
    owner_id: str,
    *,
    limit: int | None = None,
    only_public: bool = True,
) -> list:
    from app.models.media_asset import MediaAsset

    if db is None:
        return []
    try:
        query = db.query(MediaAsset).filter(
            MediaAsset.owner_type == owner_type,
            MediaAsset.owner_id == owner_id,
        )
        if only_public:
            query = query.filter(
                MediaAsset.attachable.is_(True),
                MediaAsset.visibility == VISIBILITY_STUDENT,
            )
        query = query.order_by(MediaAsset.created_at.asc(), MediaAsset.id.asc())
        if limit is not None:
            query = query.limit(max(1, int(limit)))
        return list(query.all())
    except Exception:  # noqa: BLE001 - attachments are best-effort
        logger.exception("Media lookup failed for %s/%s", owner_type, owner_id)
        return []


def archive_document_original(
    db,
    document_id,
    data: bytes,
    filename: str,
    mime_type: str = "application/pdf",
    attachable: bool = True,
) -> bool:
    """Store an uploaded original (PDF or image) next to its Document; never raises."""
    if not data or not is_configured():
        return False
    fallback_name = f"document{mimetypes.guess_extension(mime_type) or '.bin'}"
    try:
        upload_bytes(
            OWNER_DOCUMENT,
            str(document_id),
            data,
            mime_type,
            filename or fallback_name,
            attachable=bool(attachable),
            visibility=VISIBILITY_STUDENT,
            db=db,
        )
        return True
    except MediaNotConfigured:
        return False
    except Exception:  # noqa: BLE001 - archiving must not fail ingestion
        logger.exception("Failed to archive original for document %s", document_id)
        if db is not None:
            try:
                db.rollback()
            except Exception:  # noqa: BLE001
                pass
        return False


def delete_document_media(db, document_id) -> int:
    """Remove every stored original/attachment for a deleted Document."""
    assets = assets_for_owner(
        db, OWNER_DOCUMENT, str(document_id), only_public=False
    )
    if not assets:
        return 0
    for asset in assets:
        path = getattr(asset, "storage_path", "")
        if path:
            try:
                _bucket().remove([path])
            except MediaNotConfigured:
                logger.warning("Supabase Storage unconfigured; orphaned object %s", path)
            except Exception:  # noqa: BLE001 - row cleanup still proceeds
                logger.exception("Failed to remove media object %s", path)
        if db is not None:
            db.delete(asset)
    if db is not None:
        try:
            db.commit()
        except Exception:  # noqa: BLE001 - document deletion still proceeds
            logger.exception("Failed to delete media rows for document %s", document_id)
            db.rollback()
    return len(assets)


def _source_pairs(sources: Iterable[Any]) -> list[tuple[str, float]]:
    """Normalise RetrievedChunk-like objects into (document_id, best score)."""
    best: dict[str, float] = {}
    order: list[str] = []
    for source in sources or ():
        if isinstance(source, dict):
            document_id = source.get("document_id")
            score = source.get("score", 0.0)
        else:
            document_id = getattr(source, "document_id", None)
            score = getattr(source, "score", 0.0)
        if document_id is None:
            continue
        key = str(document_id)
        try:
            value = float(score or 0.0)
        except (TypeError, ValueError):
            value = 0.0
        if key not in best:
            order.append(key)
            best[key] = value
        else:
            best[key] = max(best[key], value)
    return [(key, best[key]) for key in order]


_SENDABLE_KINDS = ("document", "image")


def _sendable_assets(assets: Iterable[Any], preferred_kind: str | None = None) -> list:
    """Keep sendable kinds, putting the preferred kind first (stable otherwise)."""
    priority = {preferred_kind: 0}
    for index, kind in enumerate(_SENDABLE_KINDS):
        priority.setdefault(kind, index + 1)
    return sorted(
        (asset for asset in assets or () if getattr(asset, "kind", "") in priority),
        key=lambda asset: priority.get(getattr(asset, "kind", ""), len(priority)),
    )


def select_attachments(
    db,
    *,
    menu_key: str | None = None,
    sources: Iterable[Any] | None = None,
    limit: int | None = None,
    preferred_kind: str | None = None,
) -> list:
    """Pick attachments for one answer.

    Menu answers attach their own files unconditionally; RAG answers attach only
    documents cited above the score threshold, in citation order. Only sendable
    (public, attachable) assets are returned; preferred_kind is put first.
    """
    cap = max(1, int(limit or settings.MEDIA_MAX_ATTACHMENTS))
    cap = min(cap, int(settings.MEDIA_MAX_ATTACHMENTS), 3)

    if menu_key:
        assets = assets_for_owner(
            db, OWNER_MENU_ITEM, menu_key, only_public=True
        )
        return _sendable_assets(assets, preferred_kind)[:cap]

    min_score = float(settings.MEDIA_ATTACH_MIN_SCORE)
    selected: list = []
    for document_id, score in _source_pairs(sources or ()):
        if score < min_score:
            continue
        assets = assets_for_owner(
            db, OWNER_DOCUMENT, document_id, only_public=True
        )
        for asset in _sendable_assets(assets, preferred_kind):
            selected.append(asset)
            if len(selected) >= cap:
                return selected
    return selected


def cached_media_id(asset) -> str | None:
    media_id = getattr(asset, "whatsapp_media_id", None)
    cached_at = getattr(asset, "media_id_cached_at", None)
    if not media_id or cached_at is None:
        return None
    if cached_at.tzinfo is None:
        cached_at = cached_at.replace(tzinfo=timezone.utc)
    max_age = timedelta(days=int(settings.MEDIA_ID_MAX_AGE_DAYS))
    if datetime.now(timezone.utc) - cached_at > max_age:
        return None
    return media_id


def ensure_media_id(asset, db=None) -> str | None:
    """Return a WhatsApp media id, uploading and caching it when needed."""
    cached = cached_media_id(asset)
    if cached:
        return cached

    from app.services import whatsapp_service

    try:
        payload = download_bytes(asset)
    except MediaError:
        return None
    media_id = whatsapp_service.upload_media(
        payload,
        mime_type=getattr(asset, "mime_type", "application/octet-stream"),
        filename=getattr(asset, "filename", "attachment"),
    )
    if not media_id:
        return None
    asset.whatsapp_media_id = media_id
    asset.media_id_cached_at = datetime.now(timezone.utc)
    if db is not None:
        try:
            db.commit()
        except Exception:  # noqa: BLE001 - cache write is best-effort
            logger.exception("Failed to cache WhatsApp media id")
            db.rollback()
    return media_id


def deliver_attachments(
    db, to_number: str, assets: Iterable[Any], *, whatsapp=None
) -> int:
    """Send each attachment after the text reply; returns how many were sent."""
    if whatsapp is None:
        from app.services import whatsapp_service as whatsapp  # type: ignore

    sent = 0
    for asset in assets or ():
        media_id = ensure_media_id(asset, db)
        if not media_id:
            continue
        kind = getattr(asset, "kind", "")
        filename = getattr(asset, "filename", "attachment")
        try:
            if kind == "image":
                result = whatsapp.send_image(to_number, media_id)
            else:
                result = whatsapp.send_document(to_number, media_id, filename=filename)
            if result is None and getattr(asset, "whatsapp_media_id", None):
                asset.whatsapp_media_id = None
                media_id = ensure_media_id(asset, db)
                if media_id:
                    result = (
                        whatsapp.send_image(to_number, media_id)
                        if kind == "image"
                        else whatsapp.send_document(
                            to_number, media_id, filename=filename
                        )
                    )
            if result is not None:
                sent += 1
        except Exception:  # noqa: BLE001 - never break the reply path
            logger.exception("Failed to send attachment %s", filename)
    return sent


def guess_mime_type(filename: str, fallback: str = "") -> str:
    guessed, _ = mimetypes.guess_type(filename or "")
    return guessed or fallback
