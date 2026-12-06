from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ProgrammeAlias(Base):
    """Map a human programme name to its timetable code.

    Class lists spell programmes out ("Bachelor of Science ...") while
    timetables use short codes ("BICT1101F"). Aliases are harvested from the
    uploaded Academics documents so timetable lookups can bridge the two.
    """

    __tablename__ = "programme_aliases"
    __table_args__ = (
        UniqueConstraint(
            "alias_key",
            "programme_code",
            name="uq_programme_alias",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid4
    )
    programme_code: Mapped[str] = mapped_column(String(80), nullable=False)
    alias: Mapped[str] = mapped_column(String(200), nullable=False)
    alias_key: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
