import asyncio
import logging
from datetime import UTC, datetime

from app.core.config import settings
from app.db.session import async_session_maker
from app.repositories.monitor_repository import MonitorRepository
from app.services.check_service import CheckResult, check_monitor
from app.services.notification_service import get_notifier, retry_pending

logger = logging.getLogger("pagewatch.worker")


async def process_one(session_maker=async_session_maker, client=None) -> bool:
    async with session_maker() as session:
        monitor = await MonitorRepository(session).claim_due(datetime.now(UTC))
        if monitor is None:
            return False
        # A rollback expires the instance, and reading monitor.id would then fail
        monitor_id = monitor.id
        try:
            result = await check_monitor(session, monitor, client)
        except Exception as e:
            await session.rollback()
            # Only the type: the text may repeat a user's URL or page content
            logger.error(
                "unexpected error for monitor %s: %s", monitor_id, type(e).__name__
            )
            return True
        if result == CheckResult.FAILED:
            logger.warning(
                "checked monitor %s: failed (%s)", monitor_id, monitor.last_error
            )
            if monitor.status == "error":
                logger.warning(
                    "monitor %s stopped after %s consecutive failures",
                    monitor_id,
                    monitor.consecutive_failures,
                )
        else:
            logger.info("checked monitor %s: %s", monitor_id, result)
        return True


async def retry_notifications(session_maker=async_session_maker) -> None:
    notifier = get_notifier()
    if notifier is None:
        return
    async with session_maker() as session:
        await retry_pending(session, notifier)


async def run_forever() -> None:
    logger.info("worker started")
    while True:
        try:
            worked = await process_one()
        except Exception as e:
            logger.error("worker iteration failed: %s", type(e).__name__)
            worked = False
        try:
            await retry_notifications()
        except Exception as e:
            logger.error("notification retry failed: %s", type(e).__name__)
        if not worked:
            await asyncio.sleep(settings.worker_poll_seconds)
