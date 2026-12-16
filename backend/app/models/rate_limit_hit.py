from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import DateTime, String, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class RateLimitHit(Base):
    """One inbound message counted against a sender's rate-limit window.

    Render may run several instances, so an in-process counter would let a
    flood hit every worker separately. Recording each accepted message here lets
    every instance share the same window; rows are pruned as they age out.
    """

    __tablename__ = "rate_limit_hits"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    sender: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
        default=lambda: datetime.now(timezone.utc),
    )
