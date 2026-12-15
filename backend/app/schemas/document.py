from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class DocumentCreate(BaseModel):
    title: str
    source_type: str
    source_url: str | None = None
    category: str | None = None
    content: str


class DocumentUpdate(BaseModel):
    title: str | None = None
    source_url: str | None = None
    category: str | None = None
    content: str | None = None


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    source_type: str
    source_url: str | None = None
    category: str | None = None
    chunked: bool
    created_at: datetime
    updated_at: datetime


class DocumentDetail(DocumentOut):
    content: str
