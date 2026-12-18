import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import settings
from app.models.change import Change
from app.models.monitor import Monitor
from app.models.notification import Notification
from app.models.snapshot import Snapshot
from app.models.user import User
from app.services import check_service, notification_service
from app.services.check_service import CheckResult, check_monitor
from app.services.notification_service import (
    dispatch_change,
    get_notifier,
    retry_pending,
)
from app.services.notifier.base import NotificationError, PermanentNotificationError
from app.services.notifier.telegram import TelegramNotifier
from app.worker.runner import process_one

CHAT_ID = 12345


class FakeNotifier:
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.calls: list[tuple[int, str]] = []

    async def send(self, chat_id: int, text: str) -> None:
        self.calls.append((chat_id, text))
        # Yield so that parallel workers really overlap
        await asyncio.sleep(0.01)
        if self.error is not None:
            raise self.error


@pytest.fixture(autouse=True)
def no_real_telegram(monkeypatch):
    """The developer's .env may hold a real token."""
    monkeypatch.setattr(settings, "telegram_bot_token", "")


@pytest.fixture
async def maker(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def session(maker):
    async with maker() as s:
        yield s


async def make_monitor(session, chat_id=CHAT_ID, language="en") -> Monitor:
    user = User(
        email="u@example.com",
        password_hash="x",
        telegram_chat_id=chat_id,
        language=language,
    )
    session.add(user)
    await session.flush()
    monitor = Monitor(
        user_id=user.id, name="Shop", url="http://8.8.8.8/", css_selector=".p"
    )
    session.add(monitor)
    await session.commit()
    return monitor


async def make_change(session, ai_summary="Price dropped", **user_fields) -> Change:
    monitor = await make_monitor(session, **user_fields)
    return await add_change(session, monitor, ai_summary)


async def add_change(session, monitor, ai_summary="Price dropped") -> Change:
    old, new = (
        Snapshot(monitor_id=monitor.id, content_hash=h, content_text=h, http_status=200)
        for h in ("a", "b")
    )
    session.add_all([old, new])
    await session.flush()
    change = Change(
        monitor_id=monitor.id,
        old_snapshot_id=old.id,
        new_snapshot_id=new.id,
        diff_text="d" * 600,
        ai_summary=ai_summary,
    )
    session.add(change)
    await session.commit()
    return change


async def all_notifications(maker) -> list[Notification]:
    # A separate session, so only committed state is visible
    async with maker() as s:
        return list((await s.execute(select(Notification))).scalars().all())


def page_client(text):
    return httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, text=f"<div class='p'>{text}</div>")
        )
    )


@pytest.mark.parametrize("token", ["", None])
def test_get_notifier_without_token(monkeypatch, token):
    monkeypatch.setattr(settings, "telegram_bot_token", token)
    assert get_notifier() is None


def test_get_notifier_with_token(monkeypatch):
    monkeypatch.setattr(settings, "telegram_bot_token", "token")
    assert isinstance(get_notifier(), TelegramNotifier)


async def test_detected_change_is_sent_once(maker, session, monkeypatch):
    fake = FakeNotifier()
    monkeypatch.setattr(notification_service, "get_notifier", lambda: fake)
    monitor = await make_monitor(session)

    async with page_client("100") as c:
        assert await check_monitor(session, monitor, c) == CheckResult.BASELINE
    assert fake.calls == []
    async with page_client("200") as c:
        assert await check_monitor(session, monitor, c) == CheckResult.CHANGED
        assert await check_monitor(session, monitor, c) == CheckResult.UNCHANGED

    [(chat_id, text)] = fake.calls
    assert chat_id == CHAT_ID
    change = (await session.execute(select(Change))).scalar_one()
    assert change.ai_summary in text
    [n] = await all_notifications(maker)
    assert (n.channel, n.status, n.attempts, n.error) == ("telegram", "sent", 1, None)
    assert n.sent_at is not None


async def test_user_without_chat_id_gets_no_notification(maker, session):
    fake = FakeNotifier()
    change = await make_change(session, chat_id=None)
    await dispatch_change(session, change.id, fake)
    assert fake.calls == []
    assert await all_notifications(maker) == []


async def test_no_notifier_creates_no_notification(maker, session):
    change = await make_change(session)
    await dispatch_change(session, change.id, None)
    assert await all_notifications(maker) == []


async def test_repeated_dispatch_does_not_duplicate(maker, session):
    fake = FakeNotifier()
    change = await make_change(session)
    await dispatch_change(session, change.id, fake)
    await dispatch_change(session, change.id, fake)
    assert len(fake.calls) == 1
    assert len(await all_notifications(maker)) == 1


async def test_temporary_error_keeps_pending(maker, session):
    change = await make_change(session)
    await dispatch_change(session, change.id, FakeNotifier(NotificationError("boom")))
    [n] = await all_notifications(maker)
    assert (n.status, n.attempts, n.error) == ("pending", 1, "boom")
    assert n.sent_at is None


async def test_fails_after_max_attempts(maker, session, monkeypatch):
    monkeypatch.setattr(settings, "notification_max_attempts", 3)
    fake = FakeNotifier(NotificationError("boom"))
    change = await make_change(session)
    await dispatch_change(session, change.id, fake)

    await retry_pending(session, fake)
    [n] = await all_notifications(maker)
    assert (n.status, n.attempts) == ("pending", 2)

    await retry_pending(session, fake)
    [n] = await all_notifications(maker)
    assert (n.status, n.attempts) == ("failed", 3)

    await retry_pending(session, fake)
    assert len(fake.calls) == 3


async def test_permanent_error_fails_immediately(maker, session):
    fake = FakeNotifier(PermanentNotificationError("blocked"))
    change = await make_change(session)
    await dispatch_change(session, change.id, fake)
    [n] = await all_notifications(maker)
    assert (n.status, n.attempts, n.error) == ("failed", 1, "blocked")


async def test_retry_delivers_previously_failed(maker, session):
    change = await make_change(session)
    await dispatch_change(session, change.id, FakeNotifier(NotificationError("boom")))
    fake = FakeNotifier()
    await retry_pending(session, fake)
    assert len(fake.calls) == 1
    [n] = await all_notifications(maker)
    assert (n.status, n.attempts, n.error) == ("sent", 2, None)
    assert n.sent_at is not None


async def test_retry_respects_limit(maker, session):
    monitor = await make_monitor(session)
    failing = FakeNotifier(NotificationError("boom"))
    for _ in range(3):
        change = await add_change(session, monitor)
        await dispatch_change(session, change.id, failing)
    fake = FakeNotifier()
    await retry_pending(session, fake, limit=2)
    assert len(fake.calls) == 2
    statuses = sorted(n.status for n in await all_notifications(maker))
    assert statuses == ["pending", "sent", "sent"]


async def test_parallel_retries_do_not_send_twice(maker, session):
    monitor = await make_monitor(session)
    failing = FakeNotifier(NotificationError("boom"))
    for _ in range(4):
        change = await add_change(session, monitor)
        await dispatch_change(session, change.id, failing)

    fake = FakeNotifier()
    async with maker() as s1, maker() as s2:
        await asyncio.gather(retry_pending(s1, fake), retry_pending(s2, fake))
    assert len(fake.calls) == 4
    assert all(n.attempts == 2 for n in await all_notifications(maker))


async def test_retry_after_telegram_unlinked_fails(maker, session):
    change = await make_change(session)
    await dispatch_change(session, change.id, FakeNotifier(NotificationError("boom")))
    user = (await session.execute(select(User))).scalar_one()
    user.telegram_chat_id = None
    await session.commit()
    fake = FakeNotifier()
    await retry_pending(session, fake)
    assert fake.calls == []
    [n] = await all_notifications(maker)
    assert n.status == "failed"


async def test_message_uses_user_language(session):
    fake = FakeNotifier()
    change = await make_change(session, language="uk", ai_summary="Ціна впала")
    await dispatch_change(session, change.id, fake)
    assert fake.calls == [
        (CHAT_ID, "Виявлено зміну: Shop\nhttp://8.8.8.8/\n\nЦіна впала")
    ]


async def test_message_falls_back_to_diff(session):
    fake = FakeNotifier()
    change = await make_change(session, ai_summary=None)
    await dispatch_change(session, change.id, fake)
    assert fake.calls[0][1].endswith("\n\n" + "d" * 500)


async def test_dispatch_crash_does_not_break_check(maker, session, monkeypatch, caplog):
    async def crash(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr(check_service, "dispatch_change", crash)
    monitor = await make_monitor(session)
    async with page_client("100") as c:
        await check_monitor(session, monitor, c)
    monitor.next_check_at = datetime.now(UTC) - timedelta(minutes=1)
    await session.commit()

    async with page_client("200") as c:
        assert await process_one(maker, c) is True

    assert "notification failed for change" in caplog.text
    assert "unexpected error" not in caplog.text
    async with maker() as s:
        change = (await s.execute(select(Change))).scalar_one()
        assert change.summary_status == "done"
