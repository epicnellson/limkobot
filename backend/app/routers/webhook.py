import hashlib
import hmac
import json
import logging
import os

from fastapi import APIRouter, BackgroundTasks, Request, Response
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.services import (
    chat_store,
    dedupe,
    rate_limit,
    reply_engine,
    reply_format,
    support_service,
    voice_service,
    whatsapp_service,
)
from app.services.privacy import mask_phone

router = APIRouter(tags=["webhook"])

logger = logging.getLogger(__name__)

_AUDIO_FILENAMES = {
    "audio/ogg": "voice.ogg",
    "audio/opus": "voice.opus",
    "audio/mpeg": "voice.mp3",
    "audio/mp4": "voice.m4a",
    "audio/aac": "voice.aac",
    "audio/amr": "voice.amr",
}

_UNSUPPORTED_REPLIES = {
    "image": "I can't read images yet.",
    "video": "I can't watch videos yet.",
    "sticker": "I can't read stickers yet.",
    "document": "I can't open documents yet.",
    "location": "I can't read locations yet.",
    "contacts": "I can't read contact cards yet.",
}


def reset_dedupe() -> None:
    dedupe.reset_dedupe()


def _process_text(from_number: str, message_text: str, message_id: str) -> None:
    if not dedupe.claim_outbound(message_id, from_number):
        logger.info("Reply for message id=%s already sent; skipping", message_id)
        return
    process_message(from_number, message_text)


def _process_audio(from_number: str, media_id: str, message_id: str) -> None:
    if not dedupe.claim_outbound(message_id, from_number):
        logger.info("Reply for message id=%s already sent; skipping", message_id)
        return
    process_audio_message(from_number, media_id)


def _answer_and_persist(
    from_number: str, message_text: str, input_type: str = "text"
) -> tuple[str, str] | None:
    if support_service.bot_is_paused(from_number):
        # A staff member owns this chat; store the message so it shows up in
        # the Support Inbox and stay silent.
        chat_store.record_user_message(from_number, message_text, input_type=input_type)
        logger.info("Bot paused for %s; message stored for staff", mask_phone(from_number))
        return None

    reply, intent_type, routing = chat_store.quick_reply(from_number, message_text)
    if isinstance(reply, (tuple, list)):
        logger.error("Reply engine returned a %s; using its first element", type(reply).__name__)
        reply = reply[0] if reply else ""
    reply = reply_format.format_for_routing(reply, routing)
    whatsapp_service.send_message(from_number, reply)
    chat_store.record_exchange(
        from_number, message_text, reply, intent_type, routing, input_type=input_type
    )
    if intent_type in support_service.SUPPORT_INTENTS:
        support_service.open_support_ticket(from_number, message_text)
    return reply, routing


def process_message(from_number: str, message_text: str) -> None:
    """Answer an incoming WhatsApp text message with a menu/rule/RAG reply."""
    logger.info(
        "Received WhatsApp message from=%s chars=%d",
        mask_phone(from_number),
        len(message_text),
    )

    if not message_text.strip():
        logger.info("No text content from %s; not replying", mask_phone(from_number))
        return

    try:
        _answer_and_persist(from_number, message_text)
    except Exception:
        logger.exception("Failed to reply to %s", mask_phone(from_number))


def process_audio_message(from_number: str, media_id: str) -> None:
    """Transcribe an inbound voice note, answer it, and reply with voice + text."""
    if not media_id:
        whatsapp_service.send_message(
            from_number,
            reply_format.format_reply(
                "I couldn't open that voice note. Please try again or type your "
                "question.\n\n" + reply_engine.MENU_HINT
            ),
        )
        return

    media = whatsapp_service.download_media(media_id)
    if media is None:
        whatsapp_service.send_message(
            from_number,
            reply_format.format_reply(
                "I couldn't download that voice note. Please try again or type "
                "your question.\n\n" + reply_engine.MENU_HINT
            ),
        )
        return

    audio_bytes, mime_type = media
    filename = _AUDIO_FILENAMES.get(mime_type.split(";")[0].strip(), "voice.ogg")
    transcript = chat_store.clean_text(
        voice_service.transcribe(
            audio_bytes, filename=filename, content_type=mime_type
        )
    ).strip()

    if not transcript:
        whatsapp_service.send_message(
            from_number,
            reply_format.format_reply(
                "I received your voice note but I can't listen to audio yet. "
                "Please type your question.\n\n" + reply_engine.MENU_HINT
            ),
        )
        return

    logger.info(
        "Transcribed voice note from=%s chars=%d", mask_phone(from_number), len(transcript)
    )

    try:
        answer = _answer_and_persist(from_number, transcript, input_type="audio")
    except Exception:
        logger.exception("Failed to answer voice note from %s", mask_phone(from_number))
        return

    if not answer:
        return

    reply, routing = answer

    if not settings.VOICE_REPLIES_ENABLED:
        return

    # Do not read a useless "still learning" message aloud; it sounds worse
    # than leaving the text reply on screen.
    if routing == "fallback" or reply_engine.is_generic_fallback(reply):
        return

    # A timetable is text-shaped (tables and line breaks); TTS reads it badly.
    if routing in reply_format.SCHEDULE_ROUTINGS or len(reply) > 800:
        return

    audio_reply = voice_service.synthesize(reply)
    if not audio_reply:
        return

    outbound_media_id = whatsapp_service.upload_media(
        audio_reply, mime_type="audio/mpeg", filename="reply.mp3"
    )
    if outbound_media_id:
        whatsapp_service.send_audio(from_number, outbound_media_id)


def _process_unsupported(from_number: str, message_type: str, message_id: str) -> None:
    if not dedupe.claim_outbound(message_id, from_number):
        logger.info("Reply for message id=%s already sent; skipping", message_id)
        return
    process_unsupported_message(from_number, message_type)


def process_unsupported_message(from_number: str, message_type: str) -> None:
    if support_service.bot_is_paused(from_number):
        chat_store.record_user_message(from_number, f"[{message_type}]")
        return

    prefix = _UNSUPPORTED_REPLIES.get(message_type, "I can't read that kind of message yet.")
    whatsapp_service.send_message(
        from_number,
        reply_format.format_reply(f"{prefix}\n\n{reply_engine.MENU_HINT}"),
    )


@router.get("/webhook/whatsapp")
async def verify_webhook(request: Request) -> Response:
    query = request.query_params
    mode = query.get("hub.mode")
    verify_token = query.get("hub.verify_token")
    challenge = query.get("hub.challenge")

    if mode == "subscribe" and verify_token and _verify_token_matches(verify_token):
        return Response(content=str(challenge), media_type="text/plain")

    return Response(status_code=403)


def _verify_token_matches(verify_token: str) -> bool:
    """Constant-time check; an unset token can never authorize a subscription."""
    expected = os.getenv("WEBHOOK_VERIFY_TOKEN", "").strip()
    if not expected:
        return False
    return hmac.compare_digest(verify_token, expected)


def _expected_phone_number_id() -> str:
    return os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip()


def _signature_is_valid(raw_body: bytes, signature_header: str | None) -> bool:
    """Verify Meta's ``X-Hub-Signature-256`` HMAC when an app secret is set.

    When ``WHATSAPP_APP_SECRET`` is not configured (local development or tests)
    the check is skipped so the webhook still works. In production the secret
    must be set, which makes forged POSTs fail with 403.
    """
    secret = os.getenv("WHATSAPP_APP_SECRET", "").strip()
    if not secret:
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    received = signature_header.split("=", 1)[1].strip()
    return hmac.compare_digest(expected, received)


@router.post("/webhook/whatsapp")
async def whatsapp_webhook(request: Request, background_tasks: BackgroundTasks) -> Response:
    raw_body = await request.body()

    if not _signature_is_valid(raw_body, request.headers.get("X-Hub-Signature-256")):
        logger.warning("Rejected WhatsApp webhook with invalid signature")
        return Response(status_code=403)

    try:
        payload = json.loads(raw_body) if raw_body else {}
    except Exception:
        payload = {}

    expected_id = _expected_phone_number_id()

    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            metadata = value.get("metadata") or {}
            phone_number_id = str(metadata.get("phone_number_id") or "")

            if expected_id and phone_number_id != expected_id:
                logger.info(
                    "Ignoring webhook for phone_number_id=%s (expected %s)",
                    phone_number_id,
                    expected_id,
                )
                continue

            for message in value.get("messages") or []:
                message_id = str(message.get("id") or "")
                from_number = message.get("from", "")

                if not await run_in_threadpool(
                    dedupe.claim_inbound, message_id, from_number
                ):
                    logger.info("Ignoring duplicate webhook message id=%s", message_id)
                    continue

                message_type = str(message.get("type") or "")

                if not rate_limit.allow_inbound(from_number):
                    logger.warning(
                        "Rate limited inbound message from=%s; dropping",
                        mask_phone(from_number),
                    )
                    continue

                if message_type == "text":
                    message_text = chat_store.clean_text(
                        (message.get("text") or {}).get("body", "")
                    )
                    background_tasks.add_task(
                        whatsapp_service.mark_read_with_typing, message_id
                    )
                    background_tasks.add_task(
                        _process_text, from_number, message_text, message_id
                    )
                elif message_type == "audio":
                    media_id = str((message.get("audio") or {}).get("id") or "")
                    background_tasks.add_task(
                        whatsapp_service.mark_read_with_typing, message_id
                    )
                    background_tasks.add_task(
                        _process_audio, from_number, media_id, message_id
                    )
                else:
                    background_tasks.add_task(
                        _process_unsupported, from_number, message_type, message_id
                    )

    return Response(content="OK", status_code=200)
