import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ssrf import UnsafeURLError, validate_url
from app.models.monitor import Monitor
from app.repositories.monitor_repository import MonitorRepository
from app.schemas.monitor import MonitorCreate, MonitorUpdate
from app.services.diff_service import InvalidPatternError, compile_patterns

MAX_MONITORS_PER_USER = 20

# What a check fetches and compares: changing any of these makes the recorded
# failures (consecutive_failures, last_error) stale
CHECK_TARGET_FIELDS = frozenset({"url", "css_selector", "ignore_patterns"})


class MonitorLimitExceededError(Exception):
    pass


class MonitorNotFoundError(Exception):
    pass


class InvalidMonitorURLError(Exception):
    pass


class InvalidMonitorPatternError(Exception):
    pass


def _check_patterns(patterns: list[str]) -> None:
    try:
        compile_patterns(patterns)
    except InvalidPatternError as e:
        raise InvalidMonitorPatternError(f"Invalid pattern: {e}") from None


def _check_url(url: str) -> None:
    try:
        validate_url(url)
    except UnsafeURLError as e:
        raise InvalidMonitorURLError(str(e)) from None


class MonitorService:
    def __init__(self, session: AsyncSession):
        self.monitors = MonitorRepository(session)

    async def create(self, user_id: uuid.UUID, data: MonitorCreate) -> Monitor:
        if await self.monitors.count_for_user(user_id) >= MAX_MONITORS_PER_USER:
            raise MonitorLimitExceededError
        _check_url(data.url)
        _check_patterns(data.ignore_patterns)
        monitor = Monitor(user_id=user_id, **data.model_dump())
        return await self.monitors.add(monitor)

    async def list(self, user_id: uuid.UUID) -> list[Monitor]:
        return await self.monitors.list_for_user(user_id)

    async def get(self, user_id: uuid.UUID, monitor_id: uuid.UUID) -> Monitor:
        monitor = await self.monitors.get_for_user(monitor_id, user_id)
        if not monitor:
            raise MonitorNotFoundError
        return monitor

    async def update(
        self, user_id: uuid.UUID, monitor_id: uuid.UUID, data: MonitorUpdate
    ) -> Monitor:
        monitor = await self.get(user_id, monitor_id)
        changes = data.model_dump(exclude_unset=True)
        if "url" in changes:
            if changes["url"] is None:
                raise InvalidMonitorURLError("URL cannot be empty")
            _check_url(changes["url"])
        if changes.get("ignore_patterns") is not None:
            _check_patterns(changes["ignore_patterns"])
        reset_failures = False
        for field, value in changes.items():
            # These columns have no "empty" value: null means "leave as is".
            # css_selector is not here, because null there removes the selector
            if value is None and field in {
                "name",
                "interval_minutes",
                "status",
                "ignore_patterns",
            }:
                continue
            if field in CHECK_TARGET_FIELDS and getattr(monitor, field) != value:
                # The old failures were about a different page or selector
                reset_failures = True
            if field == "status" and value == "active" and monitor.status != "active":
                # Resuming is a fresh start, also after an "error" stop: otherwise
                # one more failure would stop the monitor again at once
                reset_failures = True
            setattr(monitor, field, value)
        if reset_failures:
            monitor.consecutive_failures = 0
            monitor.last_error = None
        return await self.monitors.save(monitor)

    async def delete(self, user_id: uuid.UUID, monitor_id: uuid.UUID) -> None:
        monitor = await self.get(user_id, monitor_id)
        await self.monitors.delete(monitor)
