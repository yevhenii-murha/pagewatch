import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.change import Change
from app.models.monitor import Monitor
from app.models.user import User
from app.services.summary.service import SummaryService

logger = logging.getLogger("pagewatch.summary")


async def apply_summary(
    session: AsyncSession, change_id: uuid.UUID, service: SummaryService | None = None
) -> None:
    change = await session.get(Change, change_id)
    if change is None:
        return
    monitor = await session.get(Monitor, change.monitor_id)
    user = await session.get(User, monitor.user_id) if monitor else None
    language = user.language if user else "en"

    try:
        result = await (service or SummaryService()).summarize(
            change.diff_text, language
        )
    except Exception:
        logger.exception("summary failed for change %s", change_id)
        change.summary_status = "failed"
    else:
        change.ai_summary = result.summary
        change.importance = result.importance
        change.summary_status = "done"
    await session.commit()
