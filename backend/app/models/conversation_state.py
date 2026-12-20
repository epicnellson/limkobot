"""Durable per-sender conversation state (Phase 2A).

One row per WhatsApp number holds the bot's place in the conversation (the
state machine) plus a small JSON bag for the current topic. Rows expire after
``SESSION_TTL_HOURS`` of inactivity so an idle chat starts fresh on the next
message.
"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

_JSON = JSON().with_variant(JSONB, "postgresql")


class ConversationState(Base):
    __tablename__ = "conversation_states"

    phone_number: Mapped[str] = mapped_column(String(32), primary_key=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="new")
    data: Mapped[dict] = mapped_column(_JSON, nullable=False, default=dict)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
