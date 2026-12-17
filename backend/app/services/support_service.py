"""Human-support handoff between the WhatsApp bot and dashboard staff.

A conversation has a ``support_state``:

* ``bot``      - the assistant answers normally (default),
* ``waiting``  - a ticket is queued; the assistant still answers FAQs,
* ``assigned`` - a staff member owns the chat, so the bot stays silent.

While ``assigned`` the webhook only stores inbound messages; the staff member
replies from the dashboard. Resolving the ticket puts the conversation back on
``bot``.
"""

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.services.privacy import mask_phone
from app.models import Conversation, SupportTicket, User
from app.services import chat_store, email_service, whatsapp_service

logger = logging.getLogger(__name__)

SUPPORT_INTENTS = frozenset({"help", "support"})

BOT = "bot"
WAITING = "waiting"
ASSIGNED = "assigned"
RESOLVED = "resolved"
OPEN_STATES = (WAITING, ASSIGNED)

CANNED_REPLIES = (
    "Hello! A staff member is now assisting you. How can we help?",
    "Thanks for reaching out. Could you share your student ID so we can look into this?",
    "We have received your request and are checking on it. We will get back to you shortly.",
    "Please give us a few minutes while we confirm the details for you.",
    "Your issue has been noted. Is there anything else we can help you with?",
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _subject(message_text: str) -> str:
    return (message_text or "").strip()[:255] or "Support request"


def _conversation_for(db: Session, phone_number: str) -> Conversation | None:
    return (
        db.query(Conversation)
        .join(User, Conversation.user_id == User.id)
        .filter(User.phone == phone_number, Conversation.status == "active")
        .order_by(Conversation.started_at.desc())
        .first()
    )


def get_state(db: Session, phone_number: str) -> str:
    conversation = _conversation_for(db, phone_number)
    if conversation is None or conversation.support_state not in OPEN_STATES + (BOT,):
        return BOT
    return conversation.support_state


def bot_is_paused(phone_number: str) -> bool:
    """True when a staff member has taken over, so the bot must stay silent."""
    if not chat_store.database_available():
        return False

    db = SessionLocal()
    try:
        return get_state(db, phone_number) == ASSIGNED
    except Exception:  # noqa: BLE001 - never block the webhook on a lookup
        logger.exception("Support state lookup failed for %s", mask_phone(phone_number))
        return False
    finally:
        db.close()


def _open_ticket(db: Session, conversation_id) -> SupportTicket | None:
    return (
        db.query(SupportTicket)
        .filter(
            SupportTicket.conversation_id == conversation_id,
            SupportTicket.status.in_(OPEN_STATES),
        )
        .order_by(SupportTicket.created_at.desc())
        .first()
    )


def open_support_ticket(phone_number: str, message_text: str) -> str | None:
    """Queue a support ticket for this conversation; idempotent while open."""
    if not chat_store.database_available():
        return None

    db = SessionLocal()
    try:
        user, conversation = chat_store.ensure_conversation(db, phone_number)

        existing = _open_ticket(db, conversation.id)
        if existing is not None:
            existing.last_activity_at = _now()
            if not existing.subject:
                existing.subject = _subject(message_text)
            if existing.status == WAITING:
                conversation.support_state = WAITING
            db.commit()
            return str(existing.id)

        ticket = SupportTicket(
            conversation_id=conversation.id,
            user_id=user.id,
            status=WAITING,
            subject=_subject(message_text),
            created_at=_now(),
            last_activity_at=_now(),
        )
        db.add(ticket)
        conversation.support_state = WAITING
        conversation.support_requested_at = _now()
        db.commit()
        db.refresh(ticket)

        _notify_new_ticket(user, message_text)
        return str(ticket.id)
    except Exception:  # noqa: BLE001 - the student already got a reply
        db.rollback()
        logger.exception("Failed to open support ticket for %s", mask_phone(phone_number))
        return None
    finally:
        db.close()


def _notify_recipients() -> list[str]:
    """Staff addresses that get a new-ticket email (comma or semicolon list)."""
    raw = settings.SUPPORT_NOTIFY_EMAILS or settings.ADMIN_EMAIL or ""
    addresses = raw.replace(";", ",").split(",")
    return [address.strip() for address in addresses if address.strip()]


def _notification_summary(user: User, message_text: str) -> tuple[str, str]:
    name = user.full_name or "A student"
    text = (message_text or "").strip()
    if len(text) > 500:
        text = text[:497] + "..."
    return name, text


def _notify_whatsapp_admin(name: str, phone: str, message_text: str) -> None:
    """Alert the admin's WhatsApp number about a new support request."""
    admin_phone = (settings.ADMIN_PHONE or "").strip()
    if not admin_phone:
        logger.info("No ADMIN_PHONE configured; skipping WhatsApp support alert")
        return
    if not whatsapp_service.is_configured():
        logger.info("WhatsApp credentials missing; skipping WhatsApp support alert")
        return

    text = (
        "New support request from a student on WhatsApp.\n\n"
        f"Name: {name}\n"
        f"Phone: {phone}\n"
        f"Message: {message_text}\n\n"
        "Open the Support Inbox in the dashboard to claim it."
    )
    try:
        whatsapp_service.send_message(admin_phone, text)
        return
    except Exception:  # noqa: BLE001 - try the approved template next
        logger.exception(
            "Support notification WhatsApp to admin %s failed", mask_phone(admin_phone)
        )

    template = (settings.SUPPORT_NOTIFY_TEMPLATE_NAME or "").strip()
    if not template:
        return
    language = (settings.SUPPORT_NOTIFY_TEMPLATE_LANG or "en_US").strip()
    try:
        whatsapp_service.send_template(admin_phone, template, language, [name, phone, message_text])
    except Exception:  # noqa: BLE001 - notification is best-effort
        logger.exception(
            "Support notification WhatsApp template to admin %s failed",
            mask_phone(admin_phone),
        )


def is_admin_phone(phone: str | None) -> bool:
    """True when ``phone`` belongs to the configured admin WhatsApp number."""
    admin = "".join(ch for ch in str(settings.ADMIN_PHONE or "") if ch.isdigit())
    current = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if not admin or not current:
        return False
    if admin == current:
        return True
    return len(admin) >= 9 and len(current) >= 9 and (
        admin.endswith(current) or current.endswith(admin)
    )


def _notify_new_ticket(user: User, message_text: str) -> None:
    name, text = _notification_summary(user, message_text)

    # Send the WhatsApp alert first so a slow SMTP server cannot delay it.
    _notify_whatsapp_admin(name, user.phone, text)

    recipients = _notify_recipients()
    if not recipients:
        logger.info("No support notification address configured; skipping email")
    else:
        subject = f"New WhatsApp support request from {name}"
        body = (
            "A student asked for human support on WhatsApp.\n\n"
            f"Name: {name}\n"
            f"Phone: {user.phone}\n"
            f"Message: {text}\n\n"
            "Open the Support Inbox in the dashboard to claim it."
        )
        for recipient in recipients:
            try:
                email_service.send_email(recipient, subject, body)
            except Exception:  # noqa: BLE001 - notification is best-effort
                logger.exception("Support notification email to %s failed", mask_phone(recipient))


def notification_status() -> dict:
    """Whether the dashboard should warn that alerts are not wired up."""
    recipients = _notify_recipients()
    return {
        "email_configured": bool(recipients)
        and bool(settings.EMAIL_USER and settings.EMAIL_PASSWORD),
        "recipients": len(recipients),
        "uses_admin_email": not settings.SUPPORT_NOTIFY_EMAILS
        and bool(settings.ADMIN_EMAIL),
        "whatsapp_configured": bool((settings.ADMIN_PHONE or "").strip())
        and whatsapp_service.is_configured(),
        "whatsapp_template_configured": bool(
            (settings.SUPPORT_NOTIFY_TEMPLATE_NAME or "").strip()
        ),
    }
