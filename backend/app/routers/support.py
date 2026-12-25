"""Dashboard support inbox: staff claim, reply to and resolve WhatsApp tickets.

Claiming a ticket does not pause the bot; the conversation is paused only once
staff send the first reply, and returns to the bot when resolved or after
``SUPPORT_AUTO_RELEASE_HOURS`` without staff activity.
"""

from datetime import datetime, timezone
import logging
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_account, require_admin
from app.models import Conversation, Message, SupportTicket, User
from app.schemas.auth import UserOut
from app.schemas.support import (
    CannedReplyOut,
    SupportMessageOut,
    SupportNotificationsOut,
    SupportReplyIn,
    SupportTicketDetail,
    SupportTicketOut,
)
from app.services import support_service, voice_service, whatsapp_service
from app.services.privacy import mask_phone

logger = logging.getLogger(__name__)

router = APIRouter(tags=["support"])

OPEN_STATES = ("waiting", "assigned")
MAX_VOICE_BYTES = 16 * 1024 * 1024
VOICE_BODY = "[voice note]"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ticket_dict(
    ticket: SupportTicket,
    user: User | None,
    conversation: Conversation | None = None,
) -> dict:
    return {
        "id": str(ticket.id),
        "conversation_id": str(ticket.conversation_id),
        "user_id": str(ticket.user_id),
        "student_phone": user.phone if user else None,
        "student_name": user.full_name if user else None,
        "status": ticket.status or "waiting",
        "priority": ticket.priority or "normal",
        "subject": ticket.subject,
        "assigned_user_id": (
            str(ticket.assigned_user_id) if ticket.assigned_user_id else None
        ),
        "bot_paused": bool(
            conversation is not None
            and conversation.support_state == support_service.ASSIGNED
        ),
        "created_at": ticket.created_at,
        "assigned_at": ticket.assigned_at,
        "resolved_at": ticket.resolved_at,
        "last_activity_at": ticket.last_activity_at,
    }


def _message_dict(message: Message) -> dict:
    return {
        "id": message.id,
        "sender": message.sender,
        "body": message.body,
        "message_type": message.message_type or "text",
        "sender_user_id": (
            str(message.sender_user_id) if message.sender_user_id else None
        ),
        "created_at": message.created_at,
    }


def _get_ticket(db: Session, ticket_id: UUID) -> SupportTicket:
    ticket = db.get(SupportTicket, ticket_id)
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Support ticket not found"
        )
    return ticket


def _get_conversation(db: Session, ticket: SupportTicket) -> Conversation:
    conversation = db.get(Conversation, ticket.conversation_id)
    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found"
        )
    return conversation


def _replyable_ticket(
    db: Session, ticket_id: UUID, admin: User
) -> tuple[SupportTicket, User]:
    """Load a ticket the admin is allowed to reply to, plus its student."""
    ticket = _get_ticket(db, ticket_id)
    if ticket.status == "resolved":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This ticket is already resolved",
        )
    if ticket.assigned_user_id != admin.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Claim this ticket before replying",
        )

    user = db.get(User, ticket.user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Student not found"
        )
    return ticket, user


def _store_agent_message(
    db: Session,
    ticket: SupportTicket,
    admin: User,
    body: str,
    message_type: str,
) -> Message:
    message = Message(
        conversation_id=ticket.conversation_id,
        sender="agent",
        body=body,
        message_type=message_type,
        sender_user_id=admin.id,
    )
    db.add(message)
    now = _now()
    ticket.last_activity_at = now
    conversation = _get_conversation(db, ticket)
    conversation.last_message_at = now
    conversation.support_state = support_service.ASSIGNED
    conversation.assigned_user_id = admin.id
    db.commit()
    db.refresh(message)
    return message


@router.get("/admin/support/tickets", response_model=list[SupportTicketOut])
def list_tickets(
    status_filter: str = "open",
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    support_service.release_stale_assignments(db)
    query = db.query(SupportTicket, User).join(User, SupportTicket.user_id == User.id)
    if status_filter == "open":
        query = query.filter(SupportTicket.status.in_(OPEN_STATES))
    elif status_filter != "all":
        query = query.filter(SupportTicket.status == status_filter)

    rows = query.order_by(SupportTicket.last_activity_at.desc()).all()
    return [
        _ticket_dict(ticket, user, db.get(Conversation, ticket.conversation_id))
        for ticket, user in rows
    ]


@router.get("/admin/support/tickets/{ticket_id}", response_model=SupportTicketDetail)
def get_ticket(
    ticket_id: UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    support_service.release_stale_assignments(db)
    ticket = _get_ticket(db, ticket_id)
    user = db.get(User, ticket.user_id)
    messages = (
        db.query(Message)
        .filter(Message.conversation_id == ticket.conversation_id)
        .order_by(Message.created_at.asc(), Message.id.asc())
        .all()
    )
    detail = _ticket_dict(ticket, user, _get_conversation(db, ticket))
    detail["messages"] = [_message_dict(message) for message in messages]
    return detail


@router.post(
    "/admin/support/tickets/{ticket_id}/claim", response_model=SupportTicketOut
)
def claim_ticket(
    ticket_id: UUID,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    ticket = _get_ticket(db, ticket_id)
    if ticket.status == "resolved":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This ticket is already resolved",
        )
    if ticket.assigned_user_id is not None and ticket.assigned_user_id != admin.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Another staff member has already claimed this ticket",
        )

    conversation = _get_conversation(db, ticket)
    now = _now()
    ticket.status = "assigned"
    ticket.assigned_user_id = admin.id
    ticket.assigned_at = ticket.assigned_at or now
    ticket.last_activity_at = now
    # Claiming only reserves the ticket; the bot keeps answering until staff
    # send the first reply (which pauses the conversation).
    db.commit()
    db.refresh(ticket)
    return _ticket_dict(ticket, db.get(User, ticket.user_id), conversation)


@router.post(
    "/admin/support/tickets/{ticket_id}/messages",
    response_model=SupportMessageOut,
    status_code=status.HTTP_201_CREATED,
)
def reply_to_ticket(
    ticket_id: UUID,
    payload: SupportReplyIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    ticket, user = _replyable_ticket(db, ticket_id, admin)

    body = payload.body.strip()
    if not body:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Reply cannot be empty",
        )

    if not whatsapp_service.send_message(user.phone, body):
        logger.warning("WhatsApp reply could not be delivered to %s", mask_phone(user.phone))

    message = _store_agent_message(db, ticket, admin, body, "text")
    return _message_dict(message)


@router.post(
    "/admin/support/tickets/{ticket_id}/voice",
    response_model=SupportMessageOut,
    status_code=status.HTTP_201_CREATED,
)
async def reply_with_voice(
    ticket_id: UUID,
    audio: UploadFile = File(...),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    ticket, user = _replyable_ticket(db, ticket_id, admin)

    data = await audio.read()
    if not data:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Voice note is empty",
        )
    if len(data) > MAX_VOICE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Voice note is too large (16 MB limit)",
        )

    voice = voice_service.transcode_for_whatsapp(data)
    if not voice:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Could not read that audio file",
        )

    media_id = whatsapp_service.upload_media(
        voice, mime_type="audio/ogg", filename="voice.ogg"
    )
    delivered = whatsapp_service.send_audio(user.phone, media_id) if media_id else None
    if not delivered:
        logger.warning("WhatsApp voice note could not be delivered to %s", mask_phone(user.phone))
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="WhatsApp could not deliver the voice note; please retry",
        )

    message = _store_agent_message(db, ticket, admin, VOICE_BODY, "audio")
    return _message_dict(message)


@router.post(
    "/admin/support/tickets/{ticket_id}/resolve", response_model=SupportTicketOut
)
def resolve_ticket(
    ticket_id: UUID,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    ticket = _get_ticket(db, ticket_id)
    if ticket.assigned_user_id is not None and ticket.assigned_user_id != admin.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only the assigned staff member can resolve this ticket",
        )

    conversation = _get_conversation(db, ticket)
    now = _now()
    ticket.status = "resolved"
    ticket.resolved_at = now
    ticket.last_activity_at = now
    if ticket.assigned_user_id is None:
        ticket.assigned_user_id = admin.id
    conversation.support_state = "bot"
    conversation.assigned_user_id = None
    conversation.support_resolved_at = now
    db.commit()
    db.refresh(ticket)
    return _ticket_dict(ticket, db.get(User, ticket.user_id), conversation)


@router.get("/support/canned-replies", response_model=list[CannedReplyOut])
def canned_replies(
    _account: UserOut = Depends(get_current_account),
) -> list[dict]:
    return [{"body": body} for body in support_service.CANNED_REPLIES]


@router.get("/admin/support/notifications", response_model=SupportNotificationsOut)
def notification_status(
    _admin: User = Depends(require_admin),
) -> dict:
    return support_service.notification_status()
