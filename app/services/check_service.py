from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.monitor import Monitor
from app.models.snapshot import Snapshot
from app.repositories.snapshot_repository import SnapshotRepository
from app.services.extractor import (
    InvalidSelectorError,
    SelectorNotFoundError,
    content_hash,
    extract_text,
)
from app.services.fetcher import FetchError, fetch


class CheckResult(StrEnum):
    BASELINE = "baseline"
    UNCHANGED = "unchanged"
    CHANGED = "changed"
    FAILED = "failed"


async def check_monitor(
    session: AsyncSession, monitor: Monitor, client=None
) -> CheckResult:
    now = datetime.now(UTC)
    snapshots = SnapshotRepository(session)

    try:
        page = await fetch(monitor.url, client)
        text = extract_text(page.text, monitor.css_selector)
    except (FetchError, SelectorNotFoundError, InvalidSelectorError):
        monitor.consecutive_failures += 1
        monitor.last_checked_at = now
        monitor.next_check_at = now + timedelta(minutes=monitor.interval_minutes)
        if monitor.consecutive_failures >= settings.max_consecutive_failures:
            monitor.status = "error"
        await session.commit()
        return CheckResult.FAILED

    new_hash = content_hash(text)
    latest = await snapshots.get_latest(monitor.id)

    if latest is None:
        result = CheckResult.BASELINE
    elif latest.content_hash == new_hash:
        result = CheckResult.UNCHANGED
    else:
        result = CheckResult.CHANGED

    if result != CheckResult.UNCHANGED:
        await snapshots.add(
            Snapshot(
                monitor_id=monitor.id,
                content_hash=new_hash,
                content_text=text,
                http_status=page.status_code,
            )
        )

    monitor.consecutive_failures = 0
    monitor.last_checked_at = now
    monitor.next_check_at = now + timedelta(minutes=monitor.interval_minutes)
    await session.commit()
    return result
