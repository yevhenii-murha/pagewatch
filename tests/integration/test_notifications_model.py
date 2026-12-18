import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.change import Change
from app.models.monitor import Monitor
from app.models.notification import Notification
from app.models.snapshot import Snapshot
from app.models.user import User


@pytest.fixture
async def session(engine):
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s


@pytest.fixture
async def ids(session):
    """Create a change with its parents; return IDs for the notification FKs."""
    user = User(email="notify@example.com", password_hash="x")
    session.add(user)
    await session.flush()
    monitor = Monitor(user_id=user.id, name="m", url="http://8.8.8.8/")
    session.add(monitor)
    await session.flush()
    old = Snapshot(monitor_id=monitor.id, content_hash="a" * 64, content_text="a")
    new = Snapshot(monitor_id=monitor.id, content_hash="b" * 64, content_text="b")
    session.add_all([old, new])
    await session.flush()
    change = Change(
        monitor_id=monitor.id,
        old_snapshot_id=old.id,
        new_snapshot_id=new.id,
        diff_text="-a\n+b",
    )
    session.add(change)
    await session.commit()
    return {"change_id": change.id, "user_id": user.id}


async def test_defaults(session, ids):
    notification = Notification(**ids, channel="telegram")
    session.add(notification)
    await session.commit()
    await session.refresh(notification)

    assert notification.status == "pending"
    assert notification.attempts == 0
    assert notification.error is None
    assert notification.sent_at is None
    assert notification.created_at.tzinfo is not None


async def test_duplicate_change_and_channel_is_rejected(session, ids):
    session.add(Notification(**ids, channel="telegram"))
    await session.commit()

    session.add(Notification(**ids, channel="telegram"))
    with pytest.raises(IntegrityError, match="uq_notifications_change_channel"):
        await session.commit()


async def test_same_change_allows_different_channels(session, ids):
    session.add_all(
        [
            Notification(**ids, channel="telegram"),
            Notification(**ids, channel="email"),
        ]
    )
    await session.commit()

    count = await session.scalar(select(func.count()).select_from(Notification))
    assert count == 2
