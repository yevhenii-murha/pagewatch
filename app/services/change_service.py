import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.change import Change
from app.repositories.change_repository import ChangeRepository
from app.repositories.monitor_repository import MonitorRepository


class ChangeNotFoundError(Exception):
    pass


class MonitorNotFoundError(Exception):
    pass


class ChangeService:
    def __init__(self, session: AsyncSession):
        self.changes = ChangeRepository(session)
        self.monitors = MonitorRepository(session)

    async def list_for_monitor(
        self, user_id: uuid.UUID, monitor_id: uuid.UUID, limit: int, offset: int
    ) -> list[Change]:
        monitor = await self.monitors.get_for_user(monitor_id, user_id)
        if not monitor:
            raise MonitorNotFoundError
        return await self.changes.list_for_monitor(monitor_id, limit, offset)

    async def get(self, user_id: uuid.UUID, change_id: uuid.UUID) -> Change:
        change = await self.changes.get_for_user(change_id, user_id)
        if not change:
            raise ChangeNotFoundError
        return change
