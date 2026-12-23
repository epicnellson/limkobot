import logging
import os

import httpx

from app.services.privacy import mask_phone

logger = logging.getLogger(__name__)

GRAPH_API_BASE = "https://graph.facebook.com"
API_VERSION = "v25.0"
MAX_MEDIA_BYTES = 16 * 1024 * 1024


def _credentials() -> tuple[str | None, str | None]:
    return os.getenv("WHATSAPP_PHONE_NUMBER_ID"), os.getenv("WHATSAPP_ACCESS_TOKEN")


def _messages_url(phone_number_id: str) -> str:
    return f"{GRAPH_API_BASE}/{API_VERSION}/{phone_number_id}/messages"


class WhatsAppAPIError(RuntimeError):
    """Non-2xx Graph API response represented by a safe, short summary."""

    def __init__(self, summary: str, *, action: str, status_code: int | None) -> None:
        super().__init__(summary)
        self.summary = summary
        self.action = action
        self.status_code = status_code


def _safe_error_text(value, *, to_number: str | None = None,
                     access_token: str | None = None) -> str:
    text = " ".join(str(value or "").split())
    if access_token:
        text = text.replace(access_token, "***")
    if to_number:
        masked = mask_phone(to_number)
        raw_number = str(to_number)
        digits = "".join(ch for ch in raw_number if ch.isdigit())
        variants = {raw_number}
        if digits:
            variants.update((digits, f"+{digits}"))
        variants.discard("")
        for variant in sorted(variants, key=len, reverse=True):
            text = text.replace(variant, masked)
    return text[:500]


def _graph_error_details(response) -> tuple[str | None, str]:
    try:
        payload = response.json()
    except Exception:  # noqa: BLE001 - malformed error body must not mask status
        return None, ""
    if not isinstance(payload, dict):
        return None, ""
    error = payload.get("error")
    if isinstance(error, dict):
        raw_code = error.get("code")
        code = str(raw_code) if raw_code is not None else None
        raw_message = error.get("message")
        message = str(raw_message) if raw_message is not None else ""
        return code, message
    if isinstance(error, str):
        return None, error
    return None, ""


def _graph_error_summary(status: int | None, code: str | None, message: str) -> str:
    status_text = str(status) if status is not None else "unknown"
    if code and message:
        return f"{code}: {message}"
    if code:
        return f"{code}: HTTP {status_text}"
    if message:
        return f"HTTP {status_text}: {message}"
    return f"HTTP {status_text}"


def _graph_error(response, action: str, *, to_number: str | None = None,
                 access_token: str | None = None) -> WhatsAppAPIError:
    status = getattr(response, "status_code", None)
    code, raw_message = _graph_error_details(response)
    message = _safe_error_text(
        raw_message, to_number=to_number, access_token=access_token
    )
    summary = _graph_error_summary(status, code, message)
    if to_number:
        logger.error(
            "WhatsApp %s failed: HTTP %s code=%s message=%s to=%s",
            action,
            status,
            code or "<none>",
            message or "<none>",
            mask_phone(to_number),
        )
    else:
        logger.error(
            "WhatsApp %s failed: HTTP %s code=%s message=%s",
            action,
            status,
            code or "<none>",
            message or "<none>",
        )
    return WhatsAppAPIError(summary, action=action, status_code=status)


def _ensure_success(response, action: str, *, to_number: str | None = None,
                    access_token: str | None = None) -> None:
    status = getattr(response, "status_code", None)
    if status is None:
        response.raise_for_status()
        return
    if not 200 <= status < 300:
        raise _graph_error(
            response, action, to_number=to_number, access_token=access_token
        )


def download_media(media_id: str) -> tuple[bytes, str] | None:
    """Download one inbound media object; returns (bytes, mime_type)."""
    phone_number_id, access_token = _credentials()
    if not media_id or not phone_number_id or not access_token:
        logger.info("WhatsApp credentials missing; cannot download media %s", media_id)
        return None

    headers = {"Authorization": f"Bearer {access_token}"}
    try:
        with httpx.Client(timeout=15) as client:
            meta = client.get(f"{GRAPH_API_BASE}/{API_VERSION}/{media_id}", headers=headers)
            meta.raise_for_status()
            info = meta.json()
            url = info.get("url")
            if not url:
                logger.warning("Media %s has no download url", media_id)
                return None
            media = client.get(url, headers=headers)
            media.raise_for_status()
    except Exception:  # noqa: BLE001 - media is best-effort
        logger.exception("Failed to download media %s", media_id)
        return None

    content = media.content
    if not content or len(content) > MAX_MEDIA_BYTES:
        logger.warning("Media %s rejected: %s bytes", media_id, len(content))
        return None
    return content, info.get("mime_type") or "audio/ogg"


def upload_media(
    content: bytes,
    mime_type: str = "audio/mpeg",
    filename: str = "reply.mp3",
) -> str | None:
    """Upload outbound media; returns the media id."""
    phone_number_id, access_token = _credentials()
    if not content or not phone_number_id or not access_token:
        return None

    headers = {"Authorization": f"Bearer {access_token}"}
    data = {"messaging_product": "whatsapp", "type": mime_type}
    files = {"file": (filename, content, mime_type)}
    url = f"{GRAPH_API_BASE}/{API_VERSION}/{phone_number_id}/media"

    try:
        with httpx.Client(timeout=30) as client:
            response = client.post(url, headers=headers, data=data, files=files)
        _ensure_success(response, "upload_media", access_token=access_token)
        return response.json().get("id")
    except Exception:  # noqa: BLE001 - media is best-effort
        logger.exception("Failed to upload outbound media")
        return None


def mark_read_with_typing(message_id: str) -> dict | None:
    """Mark an inbound message as read and show a typing indicator.

    Best-effort: failures are logged and never raised so they cannot break the
    webhook. WhatsApp auto-dismisses the indicator when we reply or after 25s.
    """
    phone_number_id, access_token = _credentials()
    if not message_id or not phone_number_id or not access_token:
        return None

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    body = {
        "messaging_product": "whatsapp",
        "status": "read",
        "message_id": message_id,
        "typing_indicator": {"type": "text"},
    }

    try:
        with httpx.Client(timeout=10) as client:
            response = client.post(
                _messages_url(phone_number_id), headers=headers, json=body
            )
        _ensure_success(
            response, "mark_read_with_typing", access_token=access_token
        )
        return response.json()
    except Exception:  # noqa: BLE001 - typing indicator is best-effort
        logger.exception("Failed to send typing indicator for message %s", message_id)
        return None


def _as_text(text) -> str:
    """Return a sendable string; never expose a leaked tuple/object to a student."""
    if isinstance(text, str):
        return text
    if isinstance(text, (tuple, list)) and text:
        logger.warning("Coerced a %s reply to its first text element", type(text).__name__)
        return _as_text(text[0])
    return "" if text is None else str(text)


def send_message(to_number: str, text: str) -> dict | None:
    """Send a WhatsApp text message via Meta's Graph API."""
    text = _as_text(text)
    if not text.strip():
        logger.warning("Refusing to send an empty message to %s", mask_phone(to_number))
        return None
    phone_number_id, access_token = _credentials()

    if not phone_number_id or not access_token:
        logger.info(
            "WHATSAPP_PHONE_NUMBER_ID / WHATSAPP_ACCESS_TOKEN not set; "
            "skipping send to %s",
            mask_phone(to_number),
        )
        return None

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    body = {
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "text",
        "text": {"body": text},
    }

    with httpx.Client(timeout=10) as client:
        response = client.post(_messages_url(phone_number_id), headers=headers, json=body)

    _ensure_success(
        response, "send_message", to_number=to_number, access_token=access_token
    )
    return response.json()


def _send_media_message(
    to_number: str,
    media_type: str,
    media_id: str,
    *,
    filename: str | None = None,
) -> dict | None:
    """Send one already-uploaded image or document by media id."""
    if not media_id:
        return None
    phone_number_id, access_token = _credentials()
    if not phone_number_id or not access_token:
        logger.info(
            "WHATSAPP_PHONE_NUMBER_ID / WHATSAPP_ACCESS_TOKEN not set; "
            "skipping %s to %s",
            media_type,
            mask_phone(to_number),
        )
        return None

    media_object: dict[str, str] = {"id": media_id}
    if media_type == "document":
        media_object["filename"] = filename or "attachment.pdf"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    body = {
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": media_type,
        media_type: media_object,
    }

    with httpx.Client(timeout=15) as client:
        response = client.post(_messages_url(phone_number_id), headers=headers, json=body)
    _ensure_success(
        response,
        f"send_{media_type}",
        to_number=to_number,
        access_token=access_token,
    )
    return response.json()


def send_image(to_number: str, media_id: str) -> dict | None:
    """Send an image by WhatsApp media id."""
    return _send_media_message(to_number, "image", media_id)


def send_document(
    to_number: str, media_id: str, *, filename: str | None = None
) -> dict | None:
    """Send a document by WhatsApp media id."""
    return _send_media_message(to_number, "document", media_id, filename=filename)


def send_buttons(
    to_number: str,
    body_text: str,
    buttons: list[tuple[str, str]] | tuple[tuple[str, str], ...],
    footer: str | None = None,
) -> dict | None:
    """Send an interactive quick-reply message (up to 3 buttons)."""
    body_text = _as_text(body_text).strip()
    cleaned: list[tuple[str, str]] = []
    for button in buttons or ():
        if isinstance(button, dict):
            button_id = str(button.get("id") or "")
            title = str(button.get("title") or "")
        else:
            button_id, title = button
        button_id = button_id.strip()[:256]
        title = " ".join(str(title).split())[:20]
        if button_id and title:
            cleaned.append((button_id, title))
    cleaned = cleaned[:3]
    if not body_text or not cleaned:
        logger.warning("Refusing to send buttons without text/buttons to %s",
                       mask_phone(to_number))
        return None
    phone_number_id, access_token = _credentials()
    if not phone_number_id or not access_token:
        logger.info(
            "WHATSAPP_PHONE_NUMBER_ID / WHATSAPP_ACCESS_TOKEN not set; "
            "skipping buttons to %s",
            mask_phone(to_number),
        )
        return None

    interactive = {
        "type": "button",
        "body": {"text": body_text[:1024]},
        "action": {
            "buttons": [
                {"type": "reply", "reply": {"id": button_id, "title": title}}
                for button_id, title in cleaned
            ]
        },
    }
    if footer:
        interactive["footer"] = {"text": str(footer)[:60]}
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    body = {
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "interactive",
        "interactive": interactive,
    }

    with httpx.Client(timeout=10) as client:
        response = client.post(_messages_url(phone_number_id), headers=headers, json=body)

    _ensure_success(
        response, "send_buttons", to_number=to_number, access_token=access_token
    )
    return response.json()


MAX_LIST_ROWS = 10
MAX_LIST_ROW_TITLE = 24
MAX_LIST_ROW_DESCRIPTION = 72
MAX_LIST_BUTTON_TITLE = 20
MAX_LIST_SECTION_TITLE = 24


def _normalise_list_sections(sections) -> list[dict]:
    cleaned: list[dict] = []
    total = 0
    for section in sections or ():
        if not isinstance(section, dict):
            continue
        rows: list[dict] = []
        for row in section.get("rows") or ():
            if total >= MAX_LIST_ROWS:
                break
            if not isinstance(row, dict):
                continue
            row_id = " ".join(str(row.get("id") or "").split())[:200]
            title = " ".join(str(row.get("title") or "").split())[:MAX_LIST_ROW_TITLE]
            if not row_id or not title:
                continue
            entry = {"id": row_id, "title": title}
            description = " ".join(str(row.get("description") or "").split())[
                :MAX_LIST_ROW_DESCRIPTION
            ]
            if description:
                entry["description"] = description
            rows.append(entry)
            total += 1
        if not rows:
            continue
        section_title = " ".join(
            str(section.get("title") or "Options").split()
        )[:MAX_LIST_SECTION_TITLE]
        cleaned.append({"title": section_title or "Options", "rows": rows})
    return cleaned


def send_list(
    to_number: str,
    body_text: str,
    button_title: str,
    sections,
    header_text: str | None = None,
    footer: str | None = None,
) -> dict | None:
    """Send a WhatsApp interactive list (up to 10 rows across sections)."""
    body_text = _as_text(body_text).strip()
    button_title = " ".join(str(button_title or "See options").split())[
        :MAX_LIST_BUTTON_TITLE
    ]
    cleaned = _normalise_list_sections(sections)
    if not body_text or not button_title or not cleaned:
        logger.warning(
            "Refusing to send list without text/button/rows to %s",
            mask_phone(to_number),
        )
        return None
    phone_number_id, access_token = _credentials()
    if not phone_number_id or not access_token:
        logger.info(
            "WHATSAPP_PHONE_NUMBER_ID / WHATSAPP_ACCESS_TOKEN not set; "
            "skipping list to %s",
            mask_phone(to_number),
        )
        return None

    interactive: dict = {
        "type": "list",
        "body": {"text": body_text[:1024]},
        "action": {"button": button_title, "sections": cleaned},
    }
    header = " ".join(str(header_text or "").split())[:60]
    if header:
        interactive["header"] = {"type": "text", "text": header}
    if footer:
        interactive["footer"] = {"text": str(footer)[:60]}
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    body = {
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "interactive",
        "interactive": interactive,
    }

    try:
        with httpx.Client(timeout=10) as client:
            response = client.post(
                _messages_url(phone_number_id), headers=headers, json=body
            )
        _ensure_success(
            response, "send_list", to_number=to_number, access_token=access_token
        )
        return response.json()
    except Exception:  # noqa: BLE001 - caller falls back to a text menu
        logger.exception("Failed to send interactive list to %s", mask_phone(to_number))
        return None


def is_configured() -> bool:
    """Whether the Meta WhatsApp Cloud API credentials are available."""
    phone_number_id, access_token = _credentials()
    return bool(phone_number_id and access_token)


def send_template(
    to_number: str,
    template_name: str,
    language_code: str = "en_US",
    body_params: list[str] | None = None,
) -> dict | None:
    """Send an approved WhatsApp template message via Meta's Graph API."""
    phone_number_id, access_token = _credentials()
    if not phone_number_id or not access_token or not template_name:
        logger.info(
            "WhatsApp credentials or template missing; skipping template send to %s",
            mask_phone(to_number),
        )
        return None

    template = {
        "name": template_name,
        "language": {"code": language_code or "en_US"},
    }
    if body_params:
        template["components"] = [
            {
                "type": "body",
                "parameters": [
                    {"type": "text", "text": _as_text(str(param))} for param in body_params
                ],
            }
        ]

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    body = {
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "template",
        "template": template,
    }

    with httpx.Client(timeout=10) as client:
        response = client.post(_messages_url(phone_number_id), headers=headers, json=body)

    _ensure_success(
        response, "send_template", to_number=to_number, access_token=access_token
    )
    return response.json()


def send_reaction(
    to_number: str, message_id: str, emoji: str = "\U0001f44d"
) -> dict | None:
    """React to an inbound WhatsApp message with an emoji (best-effort)."""
    phone_number_id, access_token = _credentials()
    if not phone_number_id or not access_token or not message_id:
        return None

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    body = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to_number,
        "type": "reaction",
        "reaction": {"message_id": message_id, "emoji": emoji},
    }

    try:
        with httpx.Client(timeout=10) as client:
            response = client.post(_messages_url(phone_number_id), headers=headers, json=body)
        _ensure_success(
            response, "send_reaction", to_number=to_number, access_token=access_token
        )
        return response.json()
    except Exception:  # noqa: BLE001 - reaction is best-effort
        logger.exception("Failed to react to message %s", message_id)
        return None


def send_audio(to_number: str, media_id: str) -> dict | None:
    """Send a WhatsApp voice message using an uploaded media id."""
    phone_number_id, access_token = _credentials()

    if not phone_number_id or not access_token or not media_id:
        return None

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    body = {
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "audio",
        "audio": {"id": media_id},
    }

    try:
        with httpx.Client(timeout=10) as client:
            response = client.post(_messages_url(phone_number_id), headers=headers, json=body)
        _ensure_success(
            response, "send_audio", to_number=to_number, access_token=access_token
        )
        return response.json()
    except Exception:  # noqa: BLE001 - voice reply is best-effort
        logger.exception("Failed to send audio reply to %s", mask_phone(to_number))
        return None
