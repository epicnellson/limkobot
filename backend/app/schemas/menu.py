"""Request models for the staff menu editor."""

from pydantic import BaseModel


class MenuItemUpdate(BaseModel):
    key: str
    title: str | None = None
    description: str | None = None
    content: str | None = None
    sort_order: int | None = None
    enabled: bool | None = None
