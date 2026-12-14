import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Monitor
from app.models.change import Change


class ChangeRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, change: Change) -> Change:
        self.session.add(change)
        await self.session.flush()
        return change

    async def list_for_monitor(
        self, monitor_id: uuid.UUID, limit: int, offset: int
    ) -> list[Change]:
        result = await self.session.execute(
            select(Change)
            .where(Change.monitor_id == monitor_id)
            .order_by(Change.detected_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def get_for_user(
        self, change_id: uuid.UUID, user_id: uuid.UUID
    ) -> Change | None:
        result = await self.session.execute(
            select(Change)
            .join(Monitor, Monitor.id == Change.monitor_id)
            .where(Change.id == change_id, Monitor.user_id == user_id)
        )
        return result.scalar_one_or_none()
