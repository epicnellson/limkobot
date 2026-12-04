from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class TimetableSlot(Base):
    """One class slot lifted from a department timetable image.

    Structured fields stay optional because OCR is imperfect; ``raw`` always
    keeps the original cell text so an answer never has to be blank.
    """

    __tablename__ = "timetable_slots"
    __table_args__ = (
        UniqueConstraint(
            "programme",
            "semester",
            "academic_year",
            "day",
            "time",
            "course_name",
            name="uq_timetable_slot",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    programme: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    semester: Mapped[str | None] = mapped_column(String(20))
    day: Mapped[str] = mapped_column(String(12), nullable=False)
    day_order: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    time: Mapped[str] = mapped_column(String(20), nullable=False)
    time_order: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    course_code: Mapped[str | None] = mapped_column(String(40))
    course_name: Mapped[str | None] = mapped_column(String(200))
    room: Mapped[str | None] = mapped_column(String(80))
    lecturer: Mapped[str | None] = mapped_column(String(120))
    raw: Mapped[str | None] = mapped_column(Text)
    source_file: Mapped[str | None] = mapped_column(String(255))
    academic_year: Mapped[str | None] = mapped_column(String(20))
    effective_from: Mapped[date | None] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
