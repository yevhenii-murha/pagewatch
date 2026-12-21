import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Pattern = Annotated[str, Field(min_length=1, max_length=200)]


def _blank_selector_to_none(value: str | None) -> str | None:
    # Swagger and HTML forms send "" for an empty field; it means "no selector"
    if value is not None and not value.strip():
        return None
    return value


class MonitorCreate(BaseModel):
    # Shown in Swagger instead of generated "string" placeholders
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "Example Domain heading",
                    "url": "https://example.com/",
                    "css_selector": "h1",
                    "interval_minutes": 60,
                }
            ]
        }
    )

    name: str = Field(min_length=1, max_length=255)
    url: str = Field(min_length=1, max_length=2048)
    css_selector: str | None = Field(default=None, max_length=500)
    ignore_patterns: list[Pattern] = Field(default_factory=list, max_length=20)
    interval_minutes: int = Field(default=60, ge=5, le=10080)

    _normalize_selector = field_validator("css_selector")(_blank_selector_to_none)


class MonitorUpdate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "Example Domain heading",
                    "interval_minutes": 30,
                    "status": "paused",
                }
            ]
        }
    )

    name: str | None = Field(default=None, min_length=1, max_length=255)
    url: str | None = Field(default=None, min_length=1, max_length=2048)
    css_selector: str | None = Field(default=None, max_length=500)
    ignore_patterns: list[Pattern] | None = Field(default=None, max_length=20)
    interval_minutes: int | None = Field(default=None, ge=5, le=10080)
    status: Literal["active", "paused"] | None = None

    _normalize_selector = field_validator("css_selector")(_blank_selector_to_none)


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
    last_error: str | None
    created_at: datetime
