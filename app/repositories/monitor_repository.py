import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.monitor import Monitor


class MonitorRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def count_for_user(self, user_id: uuid.UUID) -> int:
        result = await self.session.execute(
            select(func.count()).select_from(Monitor).where(Monitor.user_id == user_id)
        )
        return result.scalar_one()

    async def list_for_user(self, user_id: uuid.UUID) -> list[Monitor]:
        result = await self.session.execute(
            select(Monitor)
            .where(Monitor.user_id == user_id)
            .order_by(Monitor.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_for_user(
        self, monitor_id: uuid.UUID, user_id: uuid.UUID
    ) -> Monitor | None:
        result = await self.session.execute(
            select(Monitor).where(Monitor.id == monitor_id, Monitor.user_id == user_id)
        )
        return result.scalar_one_or_none()

    async def add(self, monitor: Monitor) -> Monitor:
        self.session.add(monitor)
        await self.session.commit()
        await self.session.refresh(monitor)
        return monitor

    async def save(self, monitor: Monitor) -> Monitor:
        await self.session.commit()
        await self.session.refresh(monitor)
        return monitor

    async def delete(self, monitor: Monitor) -> None:
        await self.session.delete(monitor)
        await self.session.commit()

    async def claim_due(self, now: datetime) -> Monitor | None:
        result = await self.session.execute(
            select(Monitor)
            .where(Monitor.status == "active", Monitor.next_check_at <= now)
            .order_by(Monitor.next_check_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        monitor = result.scalar_one_or_none()
        if monitor is not None:
            monitor.next_check_at = now + timedelta(
                minutes=settings.worker_lease_minutes
            )
            await self.session.commit()
        return monitor
