import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.snapshot import Snapshot


class SnapshotRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_latest(self, monitor_id: uuid.UUID) -> Snapshot | None:
        result = await self.session.execute(
            select(Snapshot)
            .where(Snapshot.monitor_id == monitor_id)
            .order_by(Snapshot.fetched_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def add(self, snapshot: Snapshot) -> Snapshot:
        self.session.add(snapshot)
        await self.session.flush()
        return snapshot
