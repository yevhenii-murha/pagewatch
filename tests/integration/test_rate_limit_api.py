import logging

import pytest

from app.core.config import Settings, settings
from tests.integration.test_auth import EMAIL, PASSWORD, login, register
from tests.integration.test_monitors import auth_headers, payload

# The agreed defaults: attempts and window in seconds
DEFAULT_LIMITS = {
    "register": (5, 3600),
    "login": (10, 300),
    "link_code": (5, 600),
    "monitor_create": (20, 3600),
}
LOGIN_LIMIT, LOGIN_WINDOW = DEFAULT_LIMITS["login"]


@pytest.fixture(autouse=True)
def default_limits(monkeypatch):
    """The defaults from config.py, whatever the developer's .env overrides."""
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    for name, (attempts, window) in DEFAULT_LIMITS.items():
        monkeypatch.setattr(settings, f"rate_limit_{name}_attempts", attempts)
        monkeypatch.setattr(settings, f"rate_limit_{name}_window_seconds", window)


def test_config_defaults_match_agreed_limits():
    defaults = Settings.model_fields
    assert defaults["rate_limit_enabled"].default is True
    for name, (attempts, window) in DEFAULT_LIMITS.items():
        assert defaults[f"rate_limit_{name}_attempts"].default == attempts
        assert defaults[f"rate_limit_{name}_window_seconds"].default == window


async def test_eleventh_login_is_rejected(client, caplog):
    await register(client)
    for _ in range(LOGIN_LIMIT):
        assert (await login(client)).status_code == 200

    resp = await login(client)
    assert resp.status_code == 429
    assert resp.json() == {"detail": "Too many requests", "code": "rate_limited"}
    assert 1 <= int(resp.headers["Retry-After"]) <= LOGIN_WINDOW
    # The log names the limit and nothing about the client
    assert "rate limit exceeded: login" in caplog.text
    assert EMAIL not in caplog.text
    assert "127.0.0.1" not in caplog.text


async def test_failed_logins_count_too(client):
    for _ in range(LOGIN_LIMIT):
        assert (await login(client, password="wrong-password")).status_code == 401
    # Even the right password is now refused: guessing gains nothing
    await register(client)
    assert (await login(client)).status_code == 429


async def test_forwarded_for_does_not_bypass_limit(client):
    await register(client)
    for i in range(LOGIN_LIMIT + 3):
        resp = await client.post(
            "/api/v1/auth/login",
            json={"email": EMAIL, "password": PASSWORD},
            headers={"X-Forwarded-For": f"203.0.113.{i}"},
        )
    assert resp.status_code == 429


async def test_register_is_limited(client):
    for i in range(5):
        assert (await register(client, email=f"u{i}@example.com")).status_code == 201
    resp = await register(client, email="third@example.com")
    assert resp.status_code == 429
    assert "Retry-After" in resp.headers


async def test_disabled_limits_allow_everything(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    await register(client)
    for _ in range(LOGIN_LIMIT + 5):
        assert (await login(client)).status_code == 200


async def test_monitor_limit_is_per_user(client):
    a = await auth_headers(client, "a@example.com")
    b = await auth_headers(client, "b@example.com")

    for _ in range(20):
        resp = await client.post("/api/v1/monitors", json=payload(), headers=a)
        assert resp.status_code == 201
    resp = await client.post("/api/v1/monitors", json=payload(), headers=a)
    assert resp.status_code == 429

    resp = await client.post("/api/v1/monitors", json=payload(), headers=b)
    assert resp.status_code == 201
    # Reading is not limited
    assert (await client.get("/api/v1/monitors", headers=a)).status_code == 200


async def test_link_code_limit_is_per_user(client):
    a = await auth_headers(client, "a@example.com")
    b = await auth_headers(client, "b@example.com")
    url = "/api/v1/telegram/link-code"

    for _ in range(5):
        assert (await client.post(url, headers=a)).status_code == 200
    assert (await client.post(url, headers=a)).status_code == 429
    assert (await client.post(url, headers=b)).status_code == 200


async def test_anonymous_request_gets_401_not_429(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_monitor_create_attempts", 0)
    resp = await client.post("/api/v1/monitors", json=payload())
    assert resp.status_code in (401, 403)


async def test_requests_within_limit_work(client, caplog):
    caplog.set_level(logging.WARNING)
    headers = await auth_headers(client)
    for _ in range(3):
        resp = await client.post("/api/v1/monitors", json=payload(), headers=headers)
        assert resp.status_code == 201
    assert "rate limit" not in caplog.text
