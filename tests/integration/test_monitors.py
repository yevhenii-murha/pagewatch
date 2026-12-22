import uuid

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import settings
from app.models.monitor import Monitor
from tests.integration.test_auth import EMAIL, PASSWORD

URL = "http://8.8.8.8/page"


async def auth_headers(client, email=EMAIL):
    await client.post(
        "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
    )
    resp = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
    )
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def payload(**overrides):
    return {"name": "Test", "url": URL, **overrides}


async def test_create_monitor(client):
    headers = await auth_headers(client)
    resp = await client.post("/api/v1/monitors", json=payload(), headers=headers)
    assert resp.status_code == 201
    body = resp.json()
    assert body["url"] == URL
    assert body["status"] == "active"
    assert body["interval_minutes"] == 60


async def test_create_requires_auth(client):
    resp = await client.post("/api/v1/monitors", json=payload())
    assert resp.status_code in (401, 403)


async def test_create_rejects_unsafe_url(client):
    headers = await auth_headers(client)
    resp = await client.post(
        "/api/v1/monitors",
        json=payload(url="http://127.0.0.1:5432"),
        headers=headers,
    )
    assert resp.status_code == 422


async def test_create_rejects_short_interval(client):
    headers = await auth_headers(client)
    resp = await client.post(
        "/api/v1/monitors", json=payload(interval_minutes=1), headers=headers
    )
    assert resp.status_code == 422


async def test_monitor_limit(client, monkeypatch):
    # Both limits are 20, and the rate limit would answer the 21st request first
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    headers = await auth_headers(client)
    for i in range(20):
        resp = await client.post(
            "/api/v1/monitors", json=payload(name=f"m{i}"), headers=headers
        )
        assert resp.status_code == 201
    resp = await client.post("/api/v1/monitors", json=payload(), headers=headers)
    assert resp.status_code == 409


async def test_list_returns_only_own_monitors(client):
    h1 = await auth_headers(client, "one@example.com")
    h2 = await auth_headers(client, "two@example.com")
    await client.post("/api/v1/monitors", json=payload(name="mine"), headers=h1)
    await client.post("/api/v1/monitors", json=payload(name="theirs"), headers=h2)

    resp = await client.get("/api/v1/monitors", headers=h1)
    assert [m["name"] for m in resp.json()] == ["mine"]


async def test_cannot_access_foreign_monitor(client):
    h1 = await auth_headers(client, "one@example.com")
    h2 = await auth_headers(client, "two@example.com")
    created = await client.post("/api/v1/monitors", json=payload(), headers=h1)
    monitor_id = created.json()["id"]

    resp = await client.get(f"/api/v1/monitors/{monitor_id}", headers=h2)
    assert resp.status_code == 404
    resp = await client.patch(
        f"/api/v1/monitors/{monitor_id}", json={"name": "x"}, headers=h2
    )
    assert resp.status_code == 404
    resp = await client.delete(f"/api/v1/monitors/{monitor_id}", headers=h2)
    assert resp.status_code == 404


async def test_update_monitor(client):
    headers = await auth_headers(client)
    created = await client.post("/api/v1/monitors", json=payload(), headers=headers)
    monitor_id = created.json()["id"]

    resp = await client.patch(
        f"/api/v1/monitors/{monitor_id}",
        json={"name": "Renamed", "status": "paused"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "Renamed"
    assert resp.json()["status"] == "paused"


async def test_update_rejects_unsafe_url(client):
    headers = await auth_headers(client)
    created = await client.post("/api/v1/monitors", json=payload(), headers=headers)
    monitor_id = created.json()["id"]

    resp = await client.patch(
        f"/api/v1/monitors/{monitor_id}",
        json={"url": "http://10.0.0.1"},
        headers=headers,
    )
    assert resp.status_code == 422


async def test_delete_monitor(client):
    headers = await auth_headers(client)
    created = await client.post("/api/v1/monitors", json=payload(), headers=headers)
    monitor_id = created.json()["id"]

    resp = await client.delete(f"/api/v1/monitors/{monitor_id}", headers=headers)
    assert resp.status_code == 204
    resp = await client.get(f"/api/v1/monitors/{monitor_id}", headers=headers)
    assert resp.status_code == 404


async def test_create_rejects_invalid_regex(client):
    headers = await auth_headers(client)
    resp = await client.post(
        "/api/v1/monitors", json=payload(ignore_patterns=["("]), headers=headers
    )
    assert resp.status_code == 422


async def test_create_accepts_valid_regex(client):
    headers = await auth_headers(client)
    resp = await client.post(
        "/api/v1/monitors",
        json=payload(ignore_patterns=[r"^updated:"]),
        headers=headers,
    )
    assert resp.status_code == 201
    assert resp.json()["ignore_patterns"] == [r"^updated:"]


async def _failing_monitor(client, engine, headers, **fields) -> str:
    """A monitor with two recorded failures, plus any other column values."""
    created = await client.post(
        "/api/v1/monitors",
        json=payload(css_selector="h1", ignore_patterns=["^x"]),
        headers=headers,
    )
    monitor_id = created.json()["id"]
    async with async_sessionmaker(engine)() as s:
        await s.execute(
            update(Monitor)
            .where(Monitor.id == uuid.UUID(monitor_id))
            .values(consecutive_failures=2, last_error="fetch_failed", **fields)
        )
        await s.commit()
    return monitor_id


@pytest.mark.parametrize(
    "change",
    [
        {"url": "http://8.8.4.4/other"},
        {"css_selector": "h2"},
        {"css_selector": None},
        {"ignore_patterns": []},
        {"status": "active"},
    ],
)
async def test_update_resets_failures(client, engine, change):
    headers = await auth_headers(client)
    # Stopped after errors, so that "status": "active" is a real resume
    monitor_id = await _failing_monitor(client, engine, headers, status="error")
    resp = await client.patch(
        f"/api/v1/monitors/{monitor_id}", json=change, headers=headers
    )
    assert resp.status_code == 200
    assert resp.json()["consecutive_failures"] == 0
    assert resp.json()["last_error"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"name": "Renamed"},
        {"interval_minutes": 30},
        {"status": "paused"},
        # The same values as before are not a change
        {"url": URL, "css_selector": "h1", "ignore_patterns": ["^x"]},
    ],
)
async def test_update_keeps_failures(client, engine, change):
    headers = await auth_headers(client)
    monitor_id = await _failing_monitor(client, engine, headers)
    resp = await client.patch(
        f"/api/v1/monitors/{monitor_id}", json=change, headers=headers
    )
    assert resp.status_code == 200
    assert resp.json()["consecutive_failures"] == 2
    assert resp.json()["last_error"] == "fetch_failed"


async def test_update_ignores_null_patterns(client):
    headers = await auth_headers(client)
    created = await client.post(
        "/api/v1/monitors", json=payload(ignore_patterns=["^x"]), headers=headers
    )
    monitor_id = created.json()["id"]
    resp = await client.patch(
        f"/api/v1/monitors/{monitor_id}",
        json={"ignore_patterns": None},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["ignore_patterns"] == ["^x"]
    # A stored JSON null used to break the list
    resp = await client.get("/api/v1/monitors", headers=headers)
    assert resp.status_code == 200
    assert resp.json()[0]["ignore_patterns"] == ["^x"]


async def test_update_rejects_invalid_regex(client):
    headers = await auth_headers(client)
    created = await client.post("/api/v1/monitors", json=payload(), headers=headers)
    resp = await client.patch(
        f"/api/v1/monitors/{created.json()['id']}",
        json={"ignore_patterns": ["["]},
        headers=headers,
    )
    assert resp.status_code == 422
