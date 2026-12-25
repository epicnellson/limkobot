from datetime import datetime

from pydantic import BaseModel, Field


class SupportTicketOut(BaseModel):
    id: str
    conversation_id: str
    user_id: str
    student_phone: str | None = None
    student_name: str | None = None
    status: str
    priority: str
    subject: str | None = None
    assigned_user_id: str | None = None
    bot_paused: bool = False
    created_at: datetime | None = None
    assigned_at: datetime | None = None
    resolved_at: datetime | None = None
    last_activity_at: datetime | None = None


class SupportMessageOut(BaseModel):
    id: int
    sender: str
    body: str
    message_type: str = "text"
    sender_user_id: str | None = None
    created_at: datetime | None = None


class SupportTicketDetail(SupportTicketOut):
    messages: list[SupportMessageOut] = Field(default_factory=list)


class SupportReplyIn(BaseModel):
    body: str = Field(min_length=1, max_length=4096)


class CannedReplyOut(BaseModel):
    body: str


class SupportNotificationsOut(BaseModel):
    email_configured: bool
    recipients: int
    uses_admin_email: bool
    whatsapp_configured: bool = False
    whatsapp_template_configured: bool = False
