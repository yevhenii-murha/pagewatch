import asyncio
import logging
from datetime import UTC, datetime

from app.core.config import settings
from app.db.session import async_session_maker
from app.repositories.monitor_repository import MonitorRepository
from app.services.check_service import check_monitor

logger = logging.getLogger("pagewatch.worker")


async def process_one(session_maker=async_session_maker, client=None) -> bool:
    async with session_maker() as session:
        monitor = await MonitorRepository(session).claim_due(datetime.now(UTC))
        if monitor is None:
            return False
        try:
            result = await check_monitor(session, monitor, client)
            logger.info("checked monitor %s: %s", monitor.id, result)
        except Exception:
            await session.rollback()
            logger.exception("unexpected error for monitor %s", monitor.id)
        return True


async def run_forever() -> None:
    logger.info("worker started")
    while True:
        try:
            worked = await process_one()
        except Exception:
            logger.exception("worker iteration failed")
            worked = False
        if not worked:
            await asyncio.sleep(settings.worker_poll_seconds)
