import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.monitor import Monitor
from app.models.snapshot import Snapshot
from app.models.user import User
from app.repositories.monitor_repository import MonitorRepository
from app.worker.runner import process_one


@pytest.fixture
async def maker(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


async def make_monitor(maker, **overrides) -> Monitor:
    async with maker() as s:
        user = User(email=f"{id(overrides)}@example.com", password_hash="x")
        s.add(user)
        await s.flush()
        m = Monitor(
            user_id=user.id,
            name="m",
            url="http://8.8.8.8/",
            css_selector=".p",
            **overrides,
        )
        s.add(m)
        await s.commit()
        return m


def ok_client():
    return httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, text="<div class='p'>1</div>")
        ),
        follow_redirects=False,
    )


def past():
    return datetime.now(UTC) - timedelta(minutes=1)


async def test_nothing_due_returns_false(maker):
    await make_monitor(maker, next_check_at=datetime.now(UTC) + timedelta(hours=1))
    async with ok_client() as c:
        assert await process_one(maker, c) is False


async def test_due_monitor_is_checked(maker):
    m = await make_monitor(maker, next_check_at=past())
    async with ok_client() as c:
        assert await process_one(maker, c) is True

    async with maker() as s:
        snaps = (await s.execute(select(Snapshot))).scalars().all()
        assert len(snaps) == 1
        refreshed = await s.get(Monitor, m.id)
        assert refreshed.next_check_at > datetime.now(UTC)


async def test_paused_monitor_is_ignored(maker):
    await make_monitor(maker, next_check_at=past(), status="paused")
    async with ok_client() as c:
        assert await process_one(maker, c) is False


async def test_claim_pushes_next_check_forward(maker):
    await make_monitor(maker, next_check_at=past())
    async with maker() as s:
        assert await MonitorRepository(s).claim_due(datetime.now(UTC)) is not None
    async with maker() as s:
        assert await MonitorRepository(s).claim_due(datetime.now(UTC)) is None


async def test_parallel_workers_do_not_take_same_monitor(maker):
    await make_monitor(maker, next_check_at=past())
    async with ok_client() as c:
        results = await asyncio.gather(process_one(maker, c), process_one(maker, c))
    assert sorted(results) == [False, True]
    async with maker() as s:
        snaps = (await s.execute(select(Snapshot))).scalars().all()
        assert len(snaps) == 1
