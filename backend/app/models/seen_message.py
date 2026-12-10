from datetime import datetime

from sqlalchemy import DateTime, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SeenMessage(Base):
    """Durable claim for one inbound WhatsApp message id.

    Meta retries a webhook for up to seven days, so the id must be remembered
    across process restarts, not only in memory.
    """

    __tablename__ = "seen_messages"

    message_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    phone_number: Mapped[str | None] = mapped_column(String(32))
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
