from typing import Literal, Protocol

from pydantic import BaseModel, Field

Importance = Literal["low", "medium", "high"]


class Summary(BaseModel):
    summary: str = Field(min_length=1, max_length=1000)
    importance: Importance


class SummaryError(Exception):
    pass


class SummaryProvider(Protocol):
    async def summarize(self, diff: str, language: str = "en") -> Summary: ...
