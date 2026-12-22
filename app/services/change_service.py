import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.change import Change
from app.models.monitor import Monitor
from app.repositories.change_repository import ChangeRepository
from app.repositories.monitor_repository import MonitorRepository


class ChangeNotFoundError(Exception):
    pass


class MonitorNotFoundError(Exception):
    pass


@dataclass
class ChangePage:
    monitor: Monitor
    changes: list[Change]
    page: int
    pages: int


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

    async def get_page(
        self, user_id: uuid.UUID, monitor_id: uuid.UUID, page: int, page_size: int
    ) -> ChangePage:
        """One page of the history; a number past the end gives the last page."""
        monitor = await self.monitors.get_for_user(monitor_id, user_id)
        if not monitor:
            raise MonitorNotFoundError
        total = await self.changes.count_for_monitor(monitor_id)
        pages = max((total + page_size - 1) // page_size, 1)
        # Also keeps the offset within what PostgreSQL accepts
        page = min(max(page, 1), pages)
        changes = await self.changes.list_for_monitor(
            monitor_id, page_size, (page - 1) * page_size
        )
        return ChangePage(monitor, changes, page, pages)

    async def get(self, user_id: uuid.UUID, change_id: uuid.UUID) -> Change:
        change = await self.changes.get_for_user(change_id, user_id)
        if not change:
            raise ChangeNotFoundError
        return change
