import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.change import Change
from app.models.monitor import Monitor
from app.models.snapshot import Snapshot
from app.models.user import User
from app.services.check_service import CheckResult, check_monitor


@pytest.fixture
async def session(engine):
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as s:
        yield s


@pytest.fixture
async def monitor(session):
    user = User(email="u@example.com", password_hash="x")
    session.add(user)
    await session.flush()
    m = Monitor(
        user_id=user.id,
        name="m",
        url="http://8.8.8.8/",
        css_selector=".price",
        interval_minutes=60,
    )
    session.add(m)
    await session.commit()
    return m


def client_returning(html: str, status: int = 200):
    def handler(request):
        return httpx.Response(status, text=html)

    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler), follow_redirects=False
    )


async def count_snapshots(session):
    result = await session.execute(select(Snapshot))
    return len(result.scalars().all())


async def test_first_check_creates_baseline(session, monitor):
    async with client_returning("<div class='price'>1200</div>") as c:
        result = await check_monitor(session, monitor, c)
    assert result == CheckResult.BASELINE
    assert await count_snapshots(session) == 1
    assert monitor.last_checked_at is not None
    assert monitor.next_check_at > monitor.last_checked_at


async def test_unchanged_does_not_add_snapshot(session, monitor):
    async with client_returning("<div class='price'>1200</div>") as c:
        await check_monitor(session, monitor, c)
        result = await check_monitor(session, monitor, c)
    assert result == CheckResult.UNCHANGED
    assert await count_snapshots(session) == 1


async def test_changed_adds_snapshot(session, monitor):
    async with client_returning("<div class='price'>1200</div>") as c:
        await check_monitor(session, monitor, c)
    async with client_returning("<div class='price'>1350</div>") as c:
        result = await check_monitor(session, monitor, c)
    assert result == CheckResult.CHANGED
    assert await count_snapshots(session) == 2


async def test_failure_increments_counter(session, monitor):
    async with client_returning("oops", status=500) as c:
        result = await check_monitor(session, monitor, c)
    assert result == CheckResult.FAILED
    assert monitor.consecutive_failures == 1
    assert monitor.status == "active"


async def test_missing_selector_counts_as_failure(session, monitor):
    async with client_returning("<div class='other'>x</div>") as c:
        result = await check_monitor(session, monitor, c)
    assert result == CheckResult.FAILED


async def test_monitor_goes_to_error_after_threshold(session, monitor):
    async with client_returning("oops", status=500) as c:
        for _ in range(5):
            await check_monitor(session, monitor, c)
    assert monitor.status == "error"


async def test_success_resets_failures(session, monitor):
    async with client_returning("oops", status=500) as c:
        await check_monitor(session, monitor, c)
    async with client_returning("<div class='price'>1</div>") as c:
        await check_monitor(session, monitor, c)
    assert monitor.consecutive_failures == 0


async def count_changes(session):
    result = await session.execute(select(Change))
    return len(result.scalars().all())


async def test_change_creates_change_record(session, monitor):
    async with client_returning("<div class='price'>1200</div>") as c:
        await check_monitor(session, monitor, c)
    async with client_returning("<div class='price'>1350</div>") as c:
        result = await check_monitor(session, monitor, c)
    assert result == CheckResult.CHANGED
    assert await count_changes(session) == 1
    change = (await session.execute(select(Change))).scalar_one()
    assert "+1350" in change.diff_text
    assert "-1200" in change.diff_text


async def test_baseline_creates_no_change(session, monitor):
    async with client_returning("<div class='price'>1200</div>") as c:
        await check_monitor(session, monitor, c)
    assert await count_changes(session) == 0


async def test_ignored_noise_is_not_a_change(session, monitor):
    monitor.css_selector = None
    monitor.ignore_patterns = ["^Updated:"]
    await session.commit()
    async with client_returning("<p>Price 1</p><p>Updated: Mon</p>") as c:
        await check_monitor(session, monitor, c)
    async with client_returning("<p>Price 1</p><p>Updated: Tue</p>") as c:
        result = await check_monitor(session, monitor, c)
    assert result == CheckResult.UNCHANGED
    assert await count_changes(session) == 0
    assert await count_snapshots(session) == 1


async def test_change_gets_summary(session, monitor):
    async with client_returning("<div class='price'>1200</div>") as c:
        await check_monitor(session, monitor, c)
    async with client_returning("<div class='price'>1350</div>") as c:
        await check_monitor(session, monitor, c)
    change = (await session.execute(select(Change))).scalar_one()
    assert change.summary_status == "done"
    assert "increased" in change.ai_summary
    assert change.importance == "low"


async def test_summary_uses_user_language(session, monitor):
    user = await session.get(User, monitor.user_id)
    user.language = "uk"
    await session.commit()
    async with client_returning("<div class='price'>1200</div>") as c:
        await check_monitor(session, monitor, c)
    async with client_returning("<div class='price'>1350</div>") as c:
        await check_monitor(session, monitor, c)
    change = (await session.execute(select(Change))).scalar_one()
    assert "зросло" in change.ai_summary
