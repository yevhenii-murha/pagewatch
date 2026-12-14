import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ChangeSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    monitor_id: uuid.UUID
    ai_summary: str | None
    importance: str | None
    summary_status: str
    detected_at: datetime


class ChangeRead(ChangeSummary):
    old_snapshot_id: uuid.UUID
    new_snapshot_id: uuid.UUID
    diff_text: str
