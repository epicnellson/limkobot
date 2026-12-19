"""Per-student finance records used by the Finance menu (Part B1)."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import Boolean, Date, DateTime, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class FinanceRecord(Base):
    __tablename__ = "finance_records"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    student_id_number: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False, index=True
    )
    registered_phone: Mapped[str | None] = mapped_column(String(32), index=True)
    full_name: Mapped[str | None] = mapped_column(String(150))
    programme: Mapped[str | None] = mapped_column(String(150))
    level: Mapped[str | None] = mapped_column(String(50))
    semester: Mapped[str | None] = mapped_column(String(50))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="NLE")
    amount_due: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0")
    )
    amount_paid: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0")
    )
    last_payment_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
