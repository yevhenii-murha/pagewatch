import pytest

from app.core.security import hash_password, verify_password
from tests.integration.test_auth import login, register

EMAIL = "long@example.com"
ASCII_72 = "x" * 72
CYRILLIC_72 = "п" * 36  # 2 bytes each in UTF-8
CYRILLIC_80 = "п" * 40


def test_byte_lengths():
    assert len(ASCII_72.encode()) == len(CYRILLIC_72.encode()) == 72
    assert len(CYRILLIC_80) == 40
    assert len(CYRILLIC_80.encode()) == 80


@pytest.mark.parametrize("password", ["x" * 73, "x" * 1000, CYRILLIC_80])
def test_verify_password_rejects_overlong_without_raising(password):
    stored = hash_password("password123")
    assert verify_password(password, stored) is False


def test_verify_password_accepts_72_bytes():
    assert verify_password(CYRILLIC_72, hash_password(CYRILLIC_72)) is True


# API


@pytest.mark.parametrize("password", ["x" * 73, "x" * 1000, CYRILLIC_80])
async def test_api_login_with_overlong_password(client, password):
    await register(client, email=EMAIL)
    resp = await login(client, email=EMAIL, password=password)
    assert resp.status_code == 401
    assert resp.json()["code"] == "invalid_credentials"


async def test_api_register_rejects_80_bytes(client):
    resp = await register(client, email=EMAIL, password=CYRILLIC_80)
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == "validation_error"
    [error] = body["detail"]
    assert error["loc"] == ["body", "password"]
    assert "72 bytes" in error["msg"]


@pytest.mark.parametrize("password", [ASCII_72, CYRILLIC_72])
async def test_api_accepts_exactly_72_bytes(client, password):
    assert (await register(client, email=EMAIL, password=password)).status_code == 201
    resp = await login(client, email=EMAIL, password=password)
    assert resp.status_code == 200


async def test_api_minimum_length_is_unchanged(client):
    resp = await register(client, email=EMAIL, password="пароль7")  # 7 characters
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["type"] == "string_too_short"


# Web forms


async def csrf(client) -> str:
    await client.get("/login")
    return client.cookies["pw_csrf"]


async def test_web_register_rejects_80_bytes(client):
    token = await csrf(client)
    resp = await client.post(
        "/register",
        data={"email": EMAIL, "password": CYRILLIC_80, "csrf_token": token},
    )
    assert resp.status_code == 422
    assert resp.headers["content-type"].startswith("text/html")
    assert "no longer than 72 bytes" in resp.text
    assert "pw_session" not in resp.cookies


async def test_web_register_accepts_72_bytes(client):
    token = await csrf(client)
    resp = await client.post(
        "/register",
        data={"email": EMAIL, "password": CYRILLIC_72, "csrf_token": token},
    )
    assert resp.status_code == 303


@pytest.mark.parametrize("password", ["x" * 73, CYRILLIC_80])
async def test_web_login_with_overlong_password(client, password):
    await register(client, email=EMAIL)
    token = await csrf(client)
    resp = await client.post(
        "/login", data={"email": EMAIL, "password": password, "csrf_token": token}
    )
    assert resp.status_code == 401
    assert "Invalid email or password." in resp.text


async def test_ukrainian_hint_mentions_bytes(client):
    resp = await client.get("/register", headers={"Accept-Language": "uk"})
    assert "не довший за 72 байти (приблизно 36 кириличних літер)" in resp.text
