"""Human-support handoff between the WhatsApp bot and dashboard staff.

A conversation has a ``support_state``:

* ``bot``      - the assistant answers normally (default),
* ``waiting``  - a ticket is queued; the assistant still answers FAQs,
* ``assigned`` - a staff member has replied, so the bot stays silent.

Claiming a ticket does not pause the bot; the first staff reply moves the
conversation to ``assigned``. Resolving the ticket puts the conversation back
on ``bot``. Assigned conversations with no staff activity for
``SUPPORT_AUTO_RELEASE_HOURS`` (default 24) are automatically released back to
``bot``.
"""

import logging
from datetime import datetime, timedelta, timezone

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


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _auto_release_hours() -> float:
    value = getattr(settings, "SUPPORT_AUTO_RELEASE_HOURS", 24)
    try:
        return float(value)
    except (TypeError, ValueError):
        return 24.0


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
    if conversation.support_state == ASSIGNED:
        release_stale_assignments(db)
    if conversation.support_state not in OPEN_STATES + (BOT,):
        return BOT
    return conversation.support_state


def release_stale_assignments(db: Session, now: datetime | None = None) -> int:
    """Return stale assigned conversations to the bot after staff inactivity.

    A ticket is stale when it is ``assigned`` and its last staff activity
    (claim or reply) is older than ``SUPPORT_AUTO_RELEASE_HOURS``. Setting that
    value to 0 disables auto-release.
    """
    hours = _auto_release_hours()
    if hours <= 0:
        return 0
    now = now or _now()
    cutoff = now - timedelta(hours=hours)
    tickets = (
        db.query(SupportTicket)
        .filter(SupportTicket.status == ASSIGNED)
        .all()
    )
    released = 0
    for ticket in tickets:
        last = _as_utc(
            ticket.last_activity_at or ticket.assigned_at or ticket.created_at
        )
        if last is not None and last > cutoff:
            continue
        open_ticket = _open_ticket(db, ticket.conversation_id)
        conversation = db.get(Conversation, ticket.conversation_id)
        if conversation is not None and (
            open_ticket is None or open_ticket.id == ticket.id
        ):
            conversation.support_state = BOT
            conversation.assigned_user_id = None
            conversation.support_resolved_at = now
        ticket.status = RESOLVED
        ticket.resolved_at = now
        ticket.last_activity_at = now
        released += 1
        user = db.get(User, ticket.user_id)
        logger.info(
            "Auto-released support conversation %s for %s after %.1fh without staff activity",
            ticket.conversation_id,
            mask_phone(user.phone if user else None),
            hours,
        )
    if released:
        db.commit()
    return released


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
