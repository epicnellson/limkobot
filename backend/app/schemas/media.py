from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class MediaAssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    owner_type: str
    owner_id: str
    kind: str
    mime_type: str
    filename: str
    size_bytes: int
    sha256: str
    attachable: bool
    visibility: str
    created_at: datetime
    updated_at: datetime


class MediaAssetUpdate(BaseModel):
    attachable: bool | None = None
    visibility: str | None = None
