from datetime import datetime

from sqlalchemy import DateTime, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class CachedAnswer(Base):
    """A synthesized RAG answer reused across identical questions.

    Keyed by a hash of the normalized query plus the programme/semester that can
    change the answer, so repeated menu taps and common questions skip both
    retrieval and the Groq call. Cleared when the knowledge base is re-ingested.
    """

    __tablename__ = "cached_answers"

    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str | None] = mapped_column(String(50))
    programme: Mapped[str | None] = mapped_column(String(100))
    semester: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
