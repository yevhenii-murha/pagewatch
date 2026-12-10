import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Pattern = Annotated[str, Field(min_length=1, max_length=200)]


class MonitorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    url: str = Field(min_length=1, max_length=2048)
    css_selector: str | None = Field(default=None, max_length=500)
    ignore_patterns: list[Pattern] = Field(default_factory=list, max_length=20)
    interval_minutes: int = Field(default=60, ge=5, le=10080)


class MonitorUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    url: str | None = Field(default=None, min_length=1, max_length=2048)
    css_selector: str | None = Field(default=None, max_length=500)
    ignore_patterns: list[Pattern] | None = Field(default=None, max_length=20)
    interval_minutes: int | None = Field(default=None, ge=5, le=10080)
    status: Literal["active", "paused"] | None = None


class MonitorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    url: str
    css_selector: str | None
    ignore_patterns: list[str]
    interval_minutes: int
    status: str
    last_checked_at: datetime | None
    next_check_at: datetime
    consecutive_failures: int
    created_at: datetime
