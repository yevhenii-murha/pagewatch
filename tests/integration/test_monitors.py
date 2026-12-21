from app.core.config import settings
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


async def test_update_rejects_invalid_regex(client):
    headers = await auth_headers(client)
    created = await client.post("/api/v1/monitors", json=payload(), headers=headers)
    resp = await client.patch(
        f"/api/v1/monitors/{created.json()['id']}",
        json={"ignore_patterns": ["["]},
        headers=headers,
    )
    assert resp.status_code == 422
