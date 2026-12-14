import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.change import Change
from app.models.snapshot import Snapshot
from tests.integration.test_monitors import auth_headers, payload


@pytest.fixture
async def maker(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


async def create_monitor(client, headers) -> str:
    resp = await client.post("/api/v1/monitors", json=payload(), headers=headers)
    return resp.json()["id"]


async def insert_change(maker, monitor_id, diff="-a\n+b") -> str:
    import uuid

    mid = uuid.UUID(monitor_id)
    async with maker() as s:
        old = Snapshot(monitor_id=mid, content_hash="a" * 64, content_text="a")
        new = Snapshot(monitor_id=mid, content_hash="b" * 64, content_text="b")
        s.add_all([old, new])
        await s.flush()
        change = Change(
            monitor_id=mid,
            old_snapshot_id=old.id,
            new_snapshot_id=new.id,
            diff_text=diff,
        )
        s.add(change)
        await s.commit()
        return str(change.id)


async def test_list_changes(client, maker):
    headers = await auth_headers(client)
    monitor_id = await create_monitor(client, headers)
    await insert_change(maker, monitor_id)
    await insert_change(maker, monitor_id)

    resp = await client.get(f"/api/v1/monitors/{monitor_id}/changes", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 2
    assert "diff_text" not in body[0]


async def test_list_changes_pagination(client, maker):
    headers = await auth_headers(client)
    monitor_id = await create_monitor(client, headers)
    for _ in range(3):
        await insert_change(maker, monitor_id)

    resp = await client.get(
        f"/api/v1/monitors/{monitor_id}/changes?limit=2&offset=2", headers=headers
    )
    assert len(resp.json()) == 1


async def test_get_change_with_diff(client, maker):
    headers = await auth_headers(client)
    monitor_id = await create_monitor(client, headers)
    change_id = await insert_change(maker, monitor_id, diff="-old\n+new")

    resp = await client.get(f"/api/v1/changes/{change_id}", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["diff_text"] == "-old\n+new"


async def test_cannot_see_foreign_changes(client, maker):
    h1 = await auth_headers(client, "one@example.com")
    h2 = await auth_headers(client, "two@example.com")
    monitor_id = await create_monitor(client, h1)
    change_id = await insert_change(maker, monitor_id)

    resp = await client.get(f"/api/v1/monitors/{monitor_id}/changes", headers=h2)
    assert resp.status_code == 404
    resp = await client.get(f"/api/v1/changes/{change_id}", headers=h2)
    assert resp.status_code == 404


async def test_changes_require_auth(client):
    resp = await client.get(
        "/api/v1/monitors/00000000-0000-0000-0000-000000000000/changes"
    )
    assert resp.status_code in (401, 403)


async def test_pagination_limits_are_validated(client):
    headers = await auth_headers(client)
    monitor_id = await create_monitor(client, headers)
    resp = await client.get(
        f"/api/v1/monitors/{monitor_id}/changes?limit=1000", headers=headers
    )
    assert resp.status_code == 422
