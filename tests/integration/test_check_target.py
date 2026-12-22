"""A new baseline after the url, selector or ignore_patterns of a monitor change."""

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.change import Change
from app.models.monitor import Monitor
from app.models.notification import Notification
from app.models.snapshot import Snapshot
from app.models.user import User
from app.schemas.monitor import MonitorUpdate
from app.services import notification_service
from app.services.check_service import CheckResult, check_monitor, target_hash
from app.services.monitor_service import MonitorService

URL = "http://8.8.8.8/"
OTHER_URL = "http://8.8.4.4/"


class RecordingNotifier:
    def __init__(self):
        self.calls: list[tuple[int, str]] = []

    async def send(self, chat_id: int, text: str) -> None:
        self.calls.append((chat_id, text))


@pytest.fixture
def notifier(monkeypatch):
    fake = RecordingNotifier()
    monkeypatch.setattr(notification_service, "get_notifier", lambda: fake)
    return fake


@pytest.fixture
def maker(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def session(maker):
    async with maker() as s:
        yield s


@pytest.fixture
async def monitor(session):
    user = User(email="u@example.com", password_hash="x", telegram_chat_id=42)
    session.add(user)
    await session.flush()
    m = Monitor(user_id=user.id, name="m", url=URL, css_selector=".p")
    session.add(m)
    await session.commit()
    return m


class Page:
    """Serves the same value in .p and .q, on every host; records the URLs."""

    def __init__(self, value: str):
        self.value = value
        self.requested: list[str] = []
        self.on_request = None

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requested.append(str(request.url))
        if self.on_request is not None:
            await self.on_request()
        html = f"<div class='p'>{self.value}</div><div class='q'>{self.value}</div>"
        return httpx.Response(200, text=html)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.MockTransport(self.handle), follow_redirects=False
        )


async def check(session, monitor, page: Page) -> CheckResult:
    async with page.client() as c:
        return await check_monitor(session, monitor, c)


async def count(session, model) -> int:
    return await session.scalar(select(func.count()).select_from(model))


async def latest_snapshot(session, monitor) -> Snapshot:
    return await session.scalar(
        select(Snapshot)
        .where(Snapshot.monitor_id == monitor.id)
        .order_by(Snapshot.fetched_at.desc())
        .limit(1)
    )


async def edit(session, monitor, **fields) -> None:
    await MonitorService(session).update(
        monitor.user_id, monitor.id, MonitorUpdate(**fields)
    )


def test_target_hash_keeps_parts_apart():
    assert target_hash("a", None, []) != target_hash("a", "", [])
    assert target_hash("a", "b", ["c"]) != target_hash("a", "b,c", [])
    assert target_hash("a", None, None) == target_hash("a", None, [])
    assert len(target_hash("a", None, [])) == 64


async def test_baseline_records_target_hash(session, monitor):
    await check(session, monitor, Page("1"))
    snapshot = await latest_snapshot(session, monitor)
    assert snapshot.target_hash == target_hash(URL, ".p", [])


@pytest.mark.parametrize(
    "fields",
    [
        {"url": OTHER_URL},
        {"css_selector": ".q"},
        {"css_selector": None},
        {"ignore_patterns": ["^zzz"]},
    ],
)
async def test_settings_change_starts_new_baseline(session, monitor, notifier, fields):
    page = Page("1")
    assert await check(session, monitor, page) == CheckResult.BASELINE
    await edit(session, monitor, **fields)

    page.value = "2"
    assert await check(session, monitor, page) == CheckResult.BASELINE
    assert await count(session, Snapshot) == 2
    assert await count(session, Change) == 0
    assert await count(session, Notification) == 0
    assert notifier.calls == []

    # Compared with the new baseline from here on
    page.value = "3"
    assert await check(session, monitor, page) == CheckResult.CHANGED
    assert await count(session, Change) == 1
    assert await count(session, Notification) == 1
    assert len(notifier.calls) == 1


@pytest.mark.parametrize("fields", [{"name": "Renamed"}, {"interval_minutes": 30}])
async def test_other_fields_keep_baseline(session, monitor, notifier, fields):
    page = Page("1")
    await check(session, monitor, page)
    await edit(session, monitor, **fields)

    page.value = "2"
    assert await check(session, monitor, page) == CheckResult.CHANGED
    assert await count(session, Change) == 1
    assert await count(session, Notification) == 1


async def _make_legacy(session, monitor) -> Snapshot:
    """Turn the latest snapshot into one stored before target_hash existed."""
    snapshot = await latest_snapshot(session, monitor)
    snapshot.target_hash = None
    await session.commit()
    return snapshot


async def test_legacy_snapshot_counts_as_match(session, monitor, notifier):
    page = Page("1")
    await check(session, monitor, page)
    await _make_legacy(session, monitor)

    page.value = "2"
    assert await check(session, monitor, page) == CheckResult.CHANGED
    assert await count(session, Notification) == 1


async def test_unchanged_check_fills_legacy_target_hash(session, monitor, notifier):
    page = Page("1")
    await check(session, monitor, page)
    legacy = await _make_legacy(session, monitor)

    assert await check(session, monitor, page) == CheckResult.UNCHANGED
    await session.refresh(legacy)
    assert legacy.target_hash == target_hash(URL, ".p", [])

    # So a settings change after that is noticed
    await edit(session, monitor, url=OTHER_URL)
    page.value = "2"
    assert await check(session, monitor, page) == CheckResult.BASELINE
    assert await count(session, Change) == 0
    assert notifier.calls == []


async def test_edit_during_check_does_not_mislabel_snapshot(
    session, maker, monitor, notifier
):
    page = Page("1")
    await check(session, monitor, page)

    async def edit_from_api():
        # Another process (the API) changes the url while the worker fetches
        async with maker() as api_session:
            await edit(api_session, monitor, url=OTHER_URL)

    page.value = "2"
    page.on_request = edit_from_api
    # The running check fetched the old url, where the value really changed
    assert await check(session, monitor, page) == CheckResult.CHANGED
    page.on_request = None
    snapshot = await latest_snapshot(session, monitor)
    assert snapshot.target_hash == target_hash(URL, ".p", [])

    # The next check uses the new url and starts its own baseline
    await session.refresh(monitor)
    assert monitor.url == OTHER_URL
    page.value = "other page"
    assert await check(session, monitor, page) == CheckResult.BASELINE
    assert page.requested == [URL, URL, OTHER_URL]
    assert await count(session, Change) == 1
    assert len(notifier.calls) == 1
