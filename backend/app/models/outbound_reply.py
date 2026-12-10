from datetime import datetime

from sqlalchemy import DateTime, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class OutboundReply(Base):
    """Durable claim for the reply to one inbound message id.

    Inserted before the Graph API call so a concurrent or restarted worker
    cannot answer the same inbound message twice.
    """

    __tablename__ = "outbound_replies"

    message_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    phone_number: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
