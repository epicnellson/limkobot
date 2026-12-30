import hashlib
import hmac
import json
import logging
import os
import re
import time

from fastapi import APIRouter, BackgroundTasks, Request, Response
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.database import SessionLocal
from app.services import (
    chat_store,
    dedupe,
    job_queue,
    job_worker,
    llm_service,
    media_service,
    menu_service,
    rate_limit,
    reply_engine,
    reply_format,
    state_store,
    support_service,
    timing,
    timetable_pdf,
    voice_service,
    whatsapp_service,
)
from app.services.privacy import mask_phone

router = APIRouter(tags=["webhook"])

logger = logging.getLogger(__name__)

_first_webhook_logged = False

_AUDIO_FILENAMES = {
    "audio/ogg": "voice.ogg",
    "audio/opus": "voice.opus",
    "audio/mpeg": "voice.mp3",
    "audio/mp4": "voice.m4a",
    "audio/aac": "voice.aac",
    "audio/amr": "voice.amr",
}

_UNSUPPORTED_REPLIES = {
    "video": "I can't watch videos yet.",
    "document": "I can't open documents yet.",
    "contacts": "I can't read contact cards yet.",
}


def reset_dedupe() -> None:
    dedupe.reset_dedupe()


def _begin_processing(message_id: str):
    timing.set_message_id(message_id)
    return timing.start_query_count()


def _end_processing(message_id: str, token) -> None:
    logger.info(
        "timing stage=db_queries count=%d message_id=%s",
        timing.finish_query_count(token),
        message_id,
    )


def _process_text(from_number: str, message_text: str, message_id: str) -> None:
    token = _begin_processing(message_id)
    try:
        with timing.timed("dedupe_outbound"):
            claimed = dedupe.claim_outbound(message_id, from_number)
        if not claimed:
            logger.info("Reply for message id=%s already sent; skipping", message_id)
            return
        if support_service.is_admin_phone(from_number) and reply_engine.is_acknowledgement(
            message_text
        ):
            logger.info("Acknowledging admin message from %s", mask_phone(from_number))
            try:
                reaction = whatsapp_service.send_reaction(from_number, message_id)
                if reaction is None:
                    whatsapp_service.send_message(from_number, "\U0001f44d")
            except Exception:  # noqa: BLE001 - ack must never break the webhook
                logger.exception("Failed to acknowledge admin message")
            return
        with timing.timed("process_total"):
            process_message(from_number, message_text)
    finally:
        _end_processing(message_id, token)


def _process_audio(from_number: str, media_id: str, message_id: str) -> None:
    token = _begin_processing(message_id)
    try:
        with timing.timed("dedupe_outbound"):
            claimed = dedupe.claim_outbound(message_id, from_number)
        if not claimed:
            logger.info("Reply for message id=%s already sent; skipping", message_id)
            return
        with timing.timed("process_total"):
            process_audio_message(from_number, media_id)
    finally:
        _end_processing(message_id, token)


def _process_image(
    from_number: str,
    media_id: str,
    caption: str,
    mime_hint: str,
    message_id: str,
) -> None:
    token = _begin_processing(message_id)
    try:
        with timing.timed("dedupe_outbound"):
            claimed = dedupe.claim_outbound(message_id, from_number)
        if not claimed:
            logger.info("Reply for message id=%s already sent; skipping", message_id)
            return
        with timing.timed("process_total"):
            process_image_message(from_number, media_id, caption, mime_hint)
    finally:
        _end_processing(message_id, token)


def _process_location(from_number: str, location: dict, message_id: str) -> None:
    token = _begin_processing(message_id)
    try:
        with timing.timed("dedupe_outbound"):
            claimed = dedupe.claim_outbound(message_id, from_number)
        if not claimed:
            logger.info("Reply for message id=%s already sent; skipping", message_id)
            return
        with timing.timed("process_total"):
            process_location_message(from_number, location)
    finally:
        _end_processing(message_id, token)


def _deliver_attachments(from_number: str, result) -> None:
    """Send private files that belong to this reply; never raises."""
    if not media_service.is_configured():
        return
    if not getattr(result, "menu_key", None) and not getattr(result, "sources", ()):
        return
    if SessionLocal is None:
        return
    db = None
    try:
        db = SessionLocal()
        assets = media_service.select_attachments(
            db,
            menu_key=result.menu_key,
            sources=result.sources,
            preferred_kind=getattr(result, "preferred_kind", None),
        )
        if assets:
            media_service.deliver_attachments(db, from_number, assets)
    except Exception:  # noqa: BLE001 - attachments are best-effort
        logger.exception("Attachment delivery failed for %s", mask_phone(from_number))
    finally:
        if db is not None:
            db.close()


_TIMETABLE_PDF_FALLBACK = (
    "I could not generate the PDF timetable just now. Here is your timetable "
    "as text instead:\n\n"
)


def _resend_timetable_text(from_number: str, reply: str) -> None:
    try:
        whatsapp_service.send_message(from_number, _TIMETABLE_PDF_FALLBACK + reply)
    except Exception:  # noqa: BLE001 - the text reply was already delivered
        logger.exception("Timetable text fallback failed for %s", mask_phone(from_number))


def _deliver_timetable_pdf(from_number: str, reply: str, result) -> None:
    """Attach the timetable PDF; on any failure resend the text timetable."""
    slots = tuple(getattr(result, "timetable_slots", ()) or ())
    if getattr(result, "routing", None) != "timetable" or not slots:
        return
    if not whatsapp_service.is_configured():
        return
    filename = timetable_pdf.filename(slots)
    try:
        content = timetable_pdf.build(slots)
    except Exception:  # noqa: BLE001 - fall back to the text reply
        logger.exception("Timetable PDF generation failed for %s", mask_phone(from_number))
        _resend_timetable_text(from_number, reply)
        return
    try:
        media_id = whatsapp_service.upload_media(
            content, mime_type="application/pdf", filename=filename
        )
    except Exception:  # noqa: BLE001 - fall back to the text reply
        logger.exception("Timetable PDF upload failed for %s", mask_phone(from_number))
        media_id = None
    if not media_id:
        _resend_timetable_text(from_number, reply)
        return
    try:
        sent = whatsapp_service.send_document(
            from_number, media_id, filename=filename
        )
    except Exception:  # noqa: BLE001 - fall back to the text reply
        logger.exception("Timetable PDF send failed for %s", mask_phone(from_number))
        sent = None
    if not sent:
        _resend_timetable_text(from_number, reply)


def _answer_and_persist(
    from_number: str, message_text: str, input_type: str = "text"
) -> tuple[str, str] | None:
    with timing.timed("bot_paused_check"):
        paused = support_service.bot_is_paused(from_number)
    if paused:
        # A staff member owns this chat; store the message so it shows up in
        # the Support Inbox and stay silent.
        chat_store.record_user_message(from_number, message_text, input_type=input_type)
        state_store.transition(from_number, state_store.HUMAN_HANDOFF)
        logger.info("Bot paused for %s; message stored for staff", mask_phone(from_number))
        return None

    with timing.timed("recent_text_dedupe"):
        repeated = not dedupe.claim_recent_text(from_number, message_text)
    if repeated:
        logger.info(
            "Repeated message from %s within %.0fs; skipping duplicate reply",
            mask_phone(from_number),
            dedupe.DUPLICATE_TEXT_TTL_SECONDS,
        )
        return None

    with timing.timed("quick_reply"):
        result = chat_store.quick_reply_result(from_number, message_text)
    reply, intent_type, routing = result.text, result.intent, result.routing
    if isinstance(reply, (tuple, list)):
        logger.error("Reply engine returned a %s; using its first element", type(reply).__name__)
        reply = reply[0] if reply else ""
    show_list = input_type == "text" and (
        reply_engine.is_full_welcome(reply)
        or reply in (reply_engine.welcome_back_text(), reply_engine.krio_welcome_back_text())
        or intent_type == "greeting"
        or routing == "clarify"
        or reply_engine.is_generic_fallback(reply)
    )
    reply = reply_format.format_for_routing(reply, routing)
    with timing.timed("send"):
        sent = False
        if show_list:
            sent = (
                whatsapp_service.send_list(
                    from_number,
                    reply[:1024],
                    "See options",
                    [{"title": "Topics", "rows": menu_service.list_rows()}],
                    header_text="LimkoBot",
                )
                is not None
            )
        if not sent:
            if show_list:
                topics = ", ".join(
                    str(item["title"]) for item in menu_service.menu_items()
                )
                whatsapp_service.send_message(
                    from_number, f"{reply}\n\nTopics: {topics}"
                )
            else:
                whatsapp_service.send_message(from_number, reply)
    with timing.timed("attachments"):
        _deliver_attachments(from_number, result)
        _deliver_timetable_pdf(from_number, reply, result)
    with timing.timed("record_exchange"):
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
                "question.\n\n" + reply_engine.FLOW_END_TEXT
            ),
        )
        return

    with timing.timed("download_media"):
        media = whatsapp_service.download_media(media_id)
    if media is None:
        whatsapp_service.send_message(
            from_number,
            reply_format.format_reply(
                "I couldn't download that voice note. Please try again or type "
                "your question.\n\n" + reply_engine.FLOW_END_TEXT
            ),
        )
        return

    audio_bytes, mime_type = media
    filename = _AUDIO_FILENAMES.get(mime_type.split(";")[0].strip(), "voice.ogg")
    with timing.timed("transcribe"):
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
                "Please type your question.\n\n" + reply_engine.FLOW_END_TEXT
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

    with timing.timed("tts"):
        audio_reply = voice_service.synthesize(reply)
    if not audio_reply:
        return

    with timing.timed("upload_audio"):
        outbound_media_id = whatsapp_service.upload_media(
            audio_reply, mime_type="audio/mpeg", filename="reply.mp3"
        )
    if outbound_media_id:
        whatsapp_service.send_audio(from_number, outbound_media_id)


_IMAGE_REFUSAL_RE = re.compile(
    r"(?:i\s*(?:can't|cannot|can not|am unable|'m unable|couldn't|could not)\s*"
    r"(?:read|see|understand|make out|tell|help|answer)|"
    r"i\s*(?:don't|do not)\s*(?:understand|know)|"
    r"(?:don't|do not)\s*know\s*what|"
    r"not sure what (?:the|this|that)|"
    r"i\s*(?:don't|do not)\s*have\s*(?:enough\s*)?information|"
    r"unable to (?:read|determine|make out|understand))",
    re.I,
)


def _looks_like_image_refusal(text: str) -> bool:
    return bool(_IMAGE_REFUSAL_RE.search(text or ""))


def _extract_image_text(image_bytes: bytes, mime_type: str) -> str:
    try:
        extracted = llm_service.extract_image_text(image_bytes, mime_type)
    except Exception:  # noqa: BLE001 - transcription is best-effort
        logger.exception("Image text extraction failed")
        return ""
    return chat_store.clean_text(extracted or "").strip()


def _send_and_record(
    from_number: str,
    user_text: str,
    reply: str,
    intent_type: str,
    routing: str,
    input_type: str,
) -> None:
    formatted = reply_format.format_for_routing(reply, routing)
    whatsapp_service.send_message(from_number, formatted)
    chat_store.record_exchange(
        from_number, user_text, reply, intent_type, routing, input_type=input_type
    )


def process_image_message(
    from_number: str, media_id: str, caption: str = "", mime_hint: str = ""
) -> None:
    """Read an inbound image/sticker with vision, or answer its caption by text."""
    caption = chat_store.clean_text(caption or "").strip()

    if support_service.bot_is_paused(from_number):
        chat_store.record_user_message(
            from_number, caption or "[image]", input_type="image"
        )
        return

    if not media_id:
        _send_and_record(
            from_number,
            caption or "[image]",
            "I couldn't open that image. Please try again or type your question.\n\n"
            + reply_engine.FLOW_END_TEXT,
            "image",
            "fallback",
            "image",
        )
        return

    with timing.timed("download_media"):
        media = whatsapp_service.download_media(media_id)
    if media is None:
        _send_and_record(
            from_number,
            caption or "[image]",
            "I couldn't download that image. Please try again or type your "
            "question.\n\n" + reply_engine.FLOW_END_TEXT,
            "image",
            "fallback",
            "image",
        )
        return

    image_bytes, mime_type = media
    mime_type = mime_type or mime_hint or "image/jpeg"

    generated = None
    try:
        with timing.timed("vision"):
            generated = llm_service.answer_image(image_bytes, mime_type, caption)
    except Exception:  # noqa: BLE001 - vision must never break the webhook
        logger.exception("Vision answer failed for %s", mask_phone(from_number))

    if generated and not _looks_like_image_refusal(generated):
        _send_and_record(
            from_number,
            caption or "[image]",
            generated,
            "image",
            "vision",
            "image",
        )
        return

    # The direct vision answer was missing or sounded like a refusal: transcribe
    # the visible text and route it through the normal lookup/RAG pipeline.
    with timing.timed("image_ocr"):
        extracted = _extract_image_text(image_bytes, mime_type)
    if extracted:
        query = extracted
        if caption and caption.lower() not in extracted.lower():
            query = f"{caption}\n\n{extracted}"
        try:
            _answer_and_persist(from_number, query, input_type="image")
        except Exception:
            logger.exception(
                "Transcribed image fallback failed for %s", mask_phone(from_number)
            )
        return

    # No readable text (or transcription unavailable): a caption is still a
    # normal question, so answer it through the regular pipeline.
    if caption:
        try:
            _answer_and_persist(from_number, caption, input_type="image")
        except Exception:
            logger.exception("Caption fallback failed for %s", mask_phone(from_number))
        return

    _send_and_record(
        from_number,
        "[image]",
        "I couldn't read the text in that image clearly. Please type your "
        "question or send a clearer picture.\n\n" + reply_engine.FLOW_END_TEXT,
        "image",
        "fallback",
        "image",
    )


def process_location_message(from_number: str, location: dict | None = None) -> None:
    """Reply to an inbound location pin with grounded campus/contact info."""
    if support_service.bot_is_paused(from_number):
        chat_store.record_user_message(from_number, "[location]", input_type="location")
        return

    logger.info("Received location pin from=%s", mask_phone(from_number))
    try:
        reply = reply_engine.location_reply()
    except Exception:  # noqa: BLE001 - location must never break the webhook
        logger.exception("Location reply failed for %s", mask_phone(from_number))
        reply = reply_engine.LOCATION_FALLBACK_TEXT

    _send_and_record(
        from_number, "[location]", reply, "location", "location", "location"
    )


def _process_unsupported(from_number: str, message_type: str, message_id: str) -> None:
    token = _begin_processing(message_id)
    try:
        with timing.timed("dedupe_outbound"):
            claimed = dedupe.claim_outbound(message_id, from_number)
        if not claimed:
            logger.info("Reply for message id=%s already sent; skipping", message_id)
            return
        with timing.timed("process_total"):
            process_unsupported_message(from_number, message_type)
    finally:
        _end_processing(message_id, token)


def process_unsupported_message(from_number: str, message_type: str) -> None:
    if support_service.bot_is_paused(from_number):
        chat_store.record_user_message(from_number, f"[{message_type}]")
        return

    prefix = _UNSUPPORTED_REPLIES.get(message_type, "I can't read that kind of message yet.")
    whatsapp_service.send_message(
        from_number,
        reply_format.format_reply(f"{prefix}\n\n{reply_engine.FLOW_END_TEXT}"),
    )


def _build_job_payload(
    message: dict, message_type: str, from_number: str, message_id: str
) -> dict:
    """Extract only the fields the worker needs from Meta's message object."""
    payload = {
        "message_id": message_id,
        "from_number": from_number,
        "message_type": message_type,
    }
    if message_type == "text":
        payload["text"] = chat_store.clean_text(
            (message.get("text") or {}).get("body", "")
        )
    elif message_type == "audio":
        payload["media_id"] = str((message.get("audio") or {}).get("id") or "")
    elif message_type in ("image", "sticker"):
        media = message.get(message_type) or {}
        payload["media_id"] = str(media.get("id") or "")
        payload["caption"] = str(media.get("caption") or "")
        payload["mime_hint"] = str(media.get("mime_type") or "")
    elif message_type == "location":
        payload["location"] = message.get("location") or {}
    elif message_type == "interactive":
        interactive = message.get("interactive") or {}
        choice = interactive.get("button_reply") or interactive.get("list_reply") or {}
        button_id = str(choice.get("id") or "")
        title = str(choice.get("title") or "")
        payload["text"] = chat_store.clean_text(
            reply_engine.suggestion_query(button_id)
            or menu_service.digit_for_id(button_id)
            or title
            or button_id
        )
    return payload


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
    started = time.perf_counter()
    raw_body = await request.body()

    if not _signature_is_valid(raw_body, request.headers.get("X-Hub-Signature-256")):
        logger.warning("Rejected WhatsApp webhook with invalid signature")
        return Response(status_code=403)

    global _first_webhook_logged
    if not _first_webhook_logged:
        _first_webhook_logged = True
        logger.info(
            "timing stage=first_webhook ms_since_process_start=%.0f",
            timing.seconds_since_start() * 1000.0,
        )

    try:
        payload = json.loads(raw_body) if raw_body else {}
    except Exception:
        payload = {}

    expected_id = _expected_phone_number_id()
    handled = 0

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
                timing.set_message_id(message_id)

                with timing.timed("dedupe_inbound"):
                    claimed = await run_in_threadpool(
                        dedupe.claim_inbound, message_id, from_number
                    )
                if not claimed:
                    logger.info("Ignoring duplicate webhook message id=%s", message_id)
                    continue

                message_type = str(message.get("type") or "")

                with timing.timed("rate_limit"):
                    allowed = rate_limit.allow_inbound(from_number)
                if not allowed:
                    logger.warning(
                        "Rate limited inbound message from=%s; dropping",
                        mask_phone(from_number),
                    )
                    continue

                handled += 1
                job_payload = _build_job_payload(
                    message, message_type, from_number, message_id
                )

                with timing.timed("enqueue_job"):
                    queued = await run_in_threadpool(
                        job_queue.persist_and_enqueue,
                        message_id,
                        from_number,
                        message_type,
                        job_payload,
                    )
                if queued == "queued":
                    # The worker will pick this up; the webhook returns now.
                    continue
                if queued == "duplicate":
                    logger.info("Job already queued for message id=%s", message_id)
                    continue

                # No durable queue available (no database or write failed):
                # process in-process as a best-effort fallback.
                background_tasks.add_task(
                    job_worker.dispatch_job,
                    job_queue.KIND_WHATSAPP_MESSAGE,
                    job_payload,
                )

    logger.info(
        "timing stage=webhook_dispatch ms=%.1f messages=%d",
        (time.perf_counter() - started) * 1000.0,
        handled,
    )
    return Response(content="OK", status_code=200)
