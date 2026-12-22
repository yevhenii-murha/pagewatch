import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.change import Change
from app.models.monitor import Monitor
from app.models.snapshot import Snapshot
from app.repositories.change_repository import ChangeRepository
from app.repositories.snapshot_repository import SnapshotRepository
from app.services.check_errors import CheckErrorCode
from app.services.diff_service import InvalidPatternError, compute_diff
from app.services.extractor import (
    InvalidSelectorError,
    SelectorNotFoundError,
    content_hash,
    extract_text,
)
from app.services.fetcher import FetchError, fetch
from app.services.notification_service import dispatch_change
from app.services.summary.apply import apply_summary

logger = logging.getLogger("pagewatch.check")


class CheckResult(StrEnum):
    BASELINE = "baseline"
    UNCHANGED = "unchanged"
    CHANGED = "changed"
    FAILED = "failed"


def target_hash(
    url: str, css_selector: str | None, ignore_patterns: list[str] | None
) -> str:
    """Fingerprint of what a check fetches and compares.

    A JSON array keeps the parts apart, so different values never serialize
    to the same text. None patterns mean the same as [] (see compute_diff).
    """
    payload = json.dumps(
        [url, css_selector, list(ignore_patterns or [])],
        ensure_ascii=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("ascii")).hexdigest()


def _mark_success(monitor: Monitor, now: datetime) -> None:
    monitor.consecutive_failures = 0
    monitor.last_error = None
    monitor.last_checked_at = now
    monitor.next_check_at = now + timedelta(minutes=monitor.interval_minutes)


async def _register_failure(
    session: AsyncSession, monitor: Monitor, now: datetime, code: CheckErrorCode
) -> CheckResult:
    monitor.consecutive_failures += 1
    monitor.last_error = code
    monitor.last_checked_at = now
    monitor.next_check_at = now + timedelta(minutes=monitor.interval_minutes)
    if monitor.consecutive_failures >= settings.max_consecutive_failures:
        monitor.status = "error"
    await session.commit()
    return CheckResult.FAILED


async def check_monitor(
    session: AsyncSession, monitor: Monitor, client=None
) -> CheckResult:
    now = datetime.now(UTC)
    snapshots = SnapshotRepository(session)
    # Read the settings once: the snapshot must be labelled with the values this
    # check really used, even if the user edits the monitor while it runs
    url = monitor.url
    css_selector = monitor.css_selector
    ignore_patterns = list(monitor.ignore_patterns or [])
    target = target_hash(url, css_selector, ignore_patterns)

    try:
        page = await fetch(url, client)
        text = extract_text(page.text, css_selector)
    except FetchError as e:
        return await _register_failure(session, monitor, now, e.code)
    except SelectorNotFoundError:
        return await _register_failure(
            session, monitor, now, CheckErrorCode.SELECTOR_NOT_FOUND
        )
    except InvalidSelectorError:
        return await _register_failure(
            session, monitor, now, CheckErrorCode.INVALID_SELECTOR
        )

    new_hash = content_hash(text)
    latest = await snapshots.get_latest(monitor.id)

    if latest is None:
        result = CheckResult.BASELINE
    elif latest.target_hash is not None and latest.target_hash != target:
        # The url, selector or patterns changed since the last snapshot: comparing
        # with it would report a change the page never had. Start a new baseline.
        # A NULL (snapshot older than the column) counts as a match.
        result = CheckResult.BASELINE
    elif latest.content_hash == new_hash:
        result = CheckResult.UNCHANGED
    else:
        try:
            diff = compute_diff(latest.content_text, text, ignore_patterns)
        except InvalidPatternError:
            return await _register_failure(
                session, monitor, now, CheckErrorCode.INVALID_PATTERN
            )
        result = CheckResult.CHANGED if diff else CheckResult.UNCHANGED

    if result == CheckResult.UNCHANGED and latest.target_hash is None:
        # An old snapshot still matches the current settings: record that, so the
        # next settings change is noticed. Committed below with the monitor state
        latest.target_hash = target

    change_id = None
    if result in (CheckResult.BASELINE, CheckResult.CHANGED):
        new_snapshot = await snapshots.add(
            Snapshot(
                monitor_id=monitor.id,
                content_hash=new_hash,
                content_text=text,
                target_hash=target,
                http_status=page.status_code,
            )
        )
        if result == CheckResult.CHANGED:
            change = await ChangeRepository(session).add(
                Change(
                    monitor_id=monitor.id,
                    old_snapshot_id=latest.id,
                    new_snapshot_id=new_snapshot.id,
                    diff_text=diff,
                )
            )
            change_id = change.id

    _mark_success(monitor, now)
    await session.commit()
    if change_id is not None:
        await apply_summary(session, change_id)
        try:
            await dispatch_change(session, change_id)
        except Exception as e:
            await session.rollback()
            logger.error(
                "notification failed for change %s: %s", change_id, type(e).__name__
            )
    return result
