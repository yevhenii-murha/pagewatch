import uuid

import pytest

from app.core.config import settings
from app.core.errors import ErrorCode
from app.main import app
from app.services import monitor_service
from tests.integration.test_auth import EMAIL, login, register
from tests.integration.test_monitors import URL, auth_headers, payload

MONITORS = "/api/v1/monitors"


def assert_error(resp, status, code, detail=None):
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body) == {"detail", "code"}
    assert body["code"] == code
    if detail is not None:
        assert body["detail"] == detail


async def create_monitor(client, headers) -> str:
    resp = await client.post(MONITORS, json=payload(), headers=headers)
    assert resp.status_code == 201
    return resp.json()["id"]


def test_error_codes_are_unique():
    values = [code.value for code in ErrorCode]
    assert len(values) == len(set(values))


# Authentication


async def test_missing_token(client):
    resp = await client.get("/api/v1/auth/me")
    assert_error(resp, 401, "not_authenticated", "Not authenticated")


async def test_invalid_token_keeps_www_authenticate(client):
    resp = await client.get(
        "/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"}
    )
    assert_error(resp, 401, "invalid_token", "Invalid or expired token")
    assert resp.headers["WWW-Authenticate"] == "Bearer"


async def test_wrong_password(client):
    await register(client)
    resp = await login(client, password="wrong-password")
    assert_error(resp, 401, "invalid_credentials", "Invalid email or password")


async def test_invalid_refresh_token(client):
    resp = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": "not-a-jwt"}
    )
    assert_error(resp, 401, "invalid_token", "Invalid or expired token")


async def test_email_taken(client):
    await register(client)
    resp = await register(client, email=EMAIL.upper())
    assert_error(resp, 409, "email_taken", "Email already registered")


# Validation


async def test_validation_error_keeps_fastapi_detail_list(client):
    resp = await register(client, password="short")
    assert_error(resp, 422, "validation_error")
    [error] = resp.json()["detail"]
    assert error["loc"] == ["body", "password"]
    assert error["type"] == "string_too_short"


async def test_validation_error_with_exception_in_context(client):
    # A failing field_validator puts the ValueError object into "ctx", which
    # the response no longer carries
    headers = await auth_headers(client)
    resp = await client.patch(
        "/api/v1/auth/me", json={"language": "xx"}, headers=headers
    )
    assert_error(resp, 422, "validation_error")
    assert "Unsupported language" in resp.json()["detail"][0]["msg"]


async def test_invalid_path_parameter(client):
    headers = await auth_headers(client)
    resp = await client.get(f"{MONITORS}/not-a-uuid", headers=headers)
    assert_error(resp, 422, "validation_error")


# Monitors


@pytest.mark.parametrize(
    ("method", "suffix"),
    [("GET", ""), ("PATCH", ""), ("DELETE", ""), ("GET", "/changes")],
)
async def test_missing_monitor(client, method, suffix):
    headers = await auth_headers(client)
    url = f"{MONITORS}/{uuid.uuid4()}{suffix}"
    resp = await client.request(method, url, json={}, headers=headers)
    assert_error(resp, 404, "monitor_not_found", "Monitor not found")


async def test_foreign_monitor_looks_missing(client):
    owner = await auth_headers(client, "owner@example.com")
    other = await auth_headers(client, "other@example.com")
    monitor_id = await create_monitor(client, owner)
    resp = await client.get(f"{MONITORS}/{monitor_id}", headers=other)
    assert_error(resp, 404, "monitor_not_found", "Monitor not found")


async def test_missing_change(client):
    headers = await auth_headers(client)
    resp = await client.get(f"/api/v1/changes/{uuid.uuid4()}", headers=headers)
    assert_error(resp, 404, "change_not_found", "Change not found")


async def test_monitor_limit(client, monkeypatch):
    monkeypatch.setattr(monitor_service, "MAX_MONITORS_PER_USER", 1)
    headers = await auth_headers(client)
    await create_monitor(client, headers)
    resp = await client.post(MONITORS, json=payload(), headers=headers)
    assert_error(resp, 409, "monitor_limit_reached", "Monitor limit reached")


@pytest.mark.parametrize("method", ["POST", "PATCH"])
async def test_url_not_allowed(client, method):
    headers = await auth_headers(client)
    body = payload(url="http://127.0.0.1/admin")
    if method == "POST":
        resp = await client.post(MONITORS, json=body, headers=headers)
    else:
        monitor_id = await create_monitor(client, headers)
        resp = await client.patch(
            f"{MONITORS}/{monitor_id}", json={"url": body["url"]}, headers=headers
        )
    assert_error(resp, 422, "url_not_allowed")
    assert isinstance(resp.json()["detail"], str)


async def test_empty_url_on_update(client):
    headers = await auth_headers(client)
    monitor_id = await create_monitor(client, headers)
    resp = await client.patch(
        f"{MONITORS}/{monitor_id}", json={"url": None}, headers=headers
    )
    assert_error(resp, 422, "url_not_allowed", "URL cannot be empty")


@pytest.mark.parametrize("method", ["POST", "PATCH"])
async def test_invalid_pattern(client, method):
    headers = await auth_headers(client)
    if method == "POST":
        resp = await client.post(
            MONITORS, json=payload(ignore_patterns=["("]), headers=headers
        )
    else:
        monitor_id = await create_monitor(client, headers)
        resp = await client.patch(
            f"{MONITORS}/{monitor_id}",
            json={"ignore_patterns": ["("]},
            headers=headers,
        )
    assert_error(resp, 422, "invalid_pattern")


# Rate limits


@pytest.fixture
def tight_limits(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    for name in ("register", "login", "link_code", "monitor_create"):
        monkeypatch.setattr(settings, f"rate_limit_{name}_attempts", 1)


async def assert_rate_limited(resp):
    assert_error(resp, 429, "rate_limited", "Too many requests")
    assert int(resp.headers["Retry-After"]) >= 1


async def test_rate_limited_by_ip(client, tight_limits):
    await register(client)
    await assert_rate_limited(await register(client, email="second@example.com"))
    await login(client)
    await assert_rate_limited(await login(client))


async def test_rate_limited_by_user(client, tight_limits, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_register_attempts", 10)
    monkeypatch.setattr(settings, "rate_limit_login_attempts", 10)
    headers = await auth_headers(client)

    await client.post("/api/v1/telegram/link-code", headers=headers)
    resp = await client.post("/api/v1/telegram/link-code", headers=headers)
    await assert_rate_limited(resp)

    await client.post(MONITORS, json=payload(), headers=headers)
    await assert_rate_limited(
        await client.post(MONITORS, json=payload(), headers=headers)
    )


# Routing


async def test_unknown_route(client):
    resp = await client.get("/api/v1/nope")
    assert_error(resp, 404, "not_found", "Not Found")


async def test_wrong_method(client):
    # An /api path: elsewhere errors are now HTML pages for the browser
    resp = await client.put("/api/v1/auth/me")
    assert_error(resp, 405, "method_not_allowed", "Method Not Allowed")
    assert "GET" in resp.headers["Allow"]


async def test_success_responses_are_unchanged(client):
    assert (await client.get("/health")).json() == {"status": "ok"}
    headers = await auth_headers(client)
    monitor = (await client.post(MONITORS, json=payload(), headers=headers)).json()
    assert "code" not in monitor
    assert monitor["url"] == URL


# OpenAPI


def operation(path, method):
    return app.openapi()["paths"][path][method]


ERROR_REF = "#/components/schemas/ErrorResponse"


def response_ref(op, status):
    return op["responses"][status]["content"]["application/json"]["schema"]["$ref"]


@pytest.mark.parametrize(
    ("path", "method", "statuses"),
    [
        ("/api/v1/auth/register", "post", ["401", "429"]),
        ("/api/v1/auth/login", "post", ["401", "429"]),
        ("/api/v1/telegram/link-code", "post", ["401", "429"]),
        ("/api/v1/monitors", "post", ["401", "409", "422", "429"]),
        ("/api/v1/monitors", "get", ["401"]),
        ("/api/v1/changes/{change_id}", "get", ["401"]),
    ],
)
def test_openapi_documents_error_responses(path, method, statuses):
    op = operation(path, method)
    for status in statuses:
        assert response_ref(op, status) == ERROR_REF


def test_openapi_success_responses_are_unchanged():
    op = operation("/api/v1/monitors", "post")
    assert response_ref(op, "201") == "#/components/schemas/MonitorRead"
    schema = app.openapi()["components"]["schemas"]["ErrorResponse"]
    assert set(schema["required"]) == {"detail", "code"}


# 422 bodies carry no submitted values


@pytest.mark.parametrize(
    ("password", "error_type"),
    [("s3cret!", "string_too_short"), ("п" * 40, "value_error")],
)
async def test_validation_error_does_not_echo_input(client, password, error_type):
    resp = await register(client, password=password)
    assert_error(resp, 422, "validation_error")
    [error] = resp.json()["detail"]
    assert set(error) == {"type", "loc", "msg"}
    assert error["type"] == error_type
    assert error["loc"] == ["body", "password"]
    assert error["msg"]
    assert password not in resp.text


async def test_validator_error_has_no_ctx(client):
    headers = await auth_headers(client)
    resp = await client.patch(
        "/api/v1/auth/me", json={"language": "xx-secret"}, headers=headers
    )
    assert_error(resp, 422, "validation_error")
    [error] = resp.json()["detail"]
    assert set(error) == {"type", "loc", "msg"}
    assert error["type"] == "value_error"
    assert error["msg"] == "Value error, Unsupported language: xx-secret"
