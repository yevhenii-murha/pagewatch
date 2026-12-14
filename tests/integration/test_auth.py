EMAIL = "test@example.com"
PASSWORD = "password123"


async def register(client, email=EMAIL, password=PASSWORD):
    return await client.post(
        "/api/v1/auth/register", json={"email": email, "password": password}
    )


async def login(client, email=EMAIL, password=PASSWORD):
    return await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )


async def test_register_success(client):
    resp = await register(client)
    assert resp.status_code == 201
    body = resp.json()
    assert body["email"] == EMAIL
    assert "password" not in body
    assert "password_hash" not in body


async def test_register_duplicate_email(client):
    await register(client)
    resp = await register(client)
    assert resp.status_code == 409


async def test_register_email_is_case_insensitive(client):
    await register(client, email="Test@Example.com")
    resp = await register(client, email="test@example.com")
    assert resp.status_code == 409


async def test_register_short_password(client):
    resp = await register(client, password="short")
    assert resp.status_code == 422


async def test_login_success(client):
    await register(client)
    resp = await login(client)
    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"]
    assert body["refresh_token"]
    assert body["token_type"] == "bearer"


async def test_login_wrong_password(client):
    await register(client)
    resp = await login(client, password="wrong-password")
    assert resp.status_code == 401


async def test_login_unknown_email(client):
    resp = await login(client, email="nobody@example.com")
    assert resp.status_code == 401


async def test_me_with_access_token(client):
    await register(client)
    tokens = (await login(client)).json()
    resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert resp.status_code == 200
    assert resp.json()["email"] == EMAIL


async def test_me_without_token(client):
    resp = await client.get("/api/v1/auth/me")
    assert resp.status_code in (401, 403)


async def test_me_rejects_refresh_token(client):
    await register(client)
    tokens = (await login(client)).json()
    resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['refresh_token']}"},
    )
    assert resp.status_code == 401


async def test_refresh_success(client):
    await register(client)
    tokens = (await login(client)).json()
    resp = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert resp.status_code == 200
    assert resp.json()["access_token"]


async def test_refresh_rejects_access_token(client):
    await register(client)
    tokens = (await login(client)).json()
    resp = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["access_token"]}
    )
    assert resp.status_code == 401


async def auth_header(client):
    await register(client)
    tokens = (await login(client)).json()
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def test_default_language_is_english(client):
    headers = await auth_header(client)
    resp = await client.get("/api/v1/auth/me", headers=headers)
    assert resp.json()["language"] == "en"


async def test_update_language(client):
    headers = await auth_header(client)
    resp = await client.patch(
        "/api/v1/auth/me", json={"language": "uk"}, headers=headers
    )
    assert resp.status_code == 200
    assert resp.json()["language"] == "uk"
    resp = await client.get("/api/v1/auth/me", headers=headers)
    assert resp.json()["language"] == "uk"


async def test_update_language_rejects_unsupported(client):
    headers = await auth_header(client)
    resp = await client.patch(
        "/api/v1/auth/me", json={"language": "xx"}, headers=headers
    )
    assert resp.status_code == 422


async def test_update_language_requires_auth(client):
    resp = await client.patch("/api/v1/auth/me", json={"language": "uk"})
    assert resp.status_code in (401, 403)
