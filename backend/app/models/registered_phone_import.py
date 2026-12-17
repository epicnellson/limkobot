from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class RegisteredPhoneImport(Base):
    """Audit row for an applied registrar roster import."""

    __tablename__ = "registered_phone_imports"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    imported_by: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    filename: Mapped[str] = mapped_column(
        String(255), nullable=False, server_default=text("''"), default=""
    )
    dry_run: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    total_rows: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    matched: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    updated: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    created: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    unchanged: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    skipped: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    conflicts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    report: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"), default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
