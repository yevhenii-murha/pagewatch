import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import settings
from app.services.telegram_link_service import consume_link_code
from tests.integration.test_auth import login, register
from tests.integration.test_monitors import auth_headers

CHAT_ID = 5_000_000_000
LINK_CODE_URL = "/api/v1/telegram/link-code"
LINK_URL = "/api/v1/telegram/link"
ME_URL = "/api/v1/auth/me"


@pytest.fixture(autouse=True)
def no_bot_username(monkeypatch):
    """The developer's .env may hold a real username."""
    monkeypatch.setattr(settings, "telegram_bot_username", None)


@pytest.fixture
def consume(engine):
    """Use a code the way the bot will: in its own session."""

    async def _consume(code, chat_id=CHAT_ID):
        async with async_sessionmaker(engine, expire_on_commit=False)() as s:
            return await consume_link_code(s, code, chat_id)

    return _consume


async def request_code(client, headers) -> str:
    resp = await client.post(LINK_CODE_URL, headers=headers)
    assert resp.status_code == 200
    return resp.json()["code"]


async def get_me(client, headers) -> dict:
    return (await client.get(ME_URL, headers=headers)).json()


@pytest.mark.parametrize(
    ("method", "url"), [("POST", LINK_CODE_URL), ("DELETE", LINK_URL)]
)
async def test_endpoints_require_auth(client, method, url):
    resp = await client.request(method, url)
    assert resp.status_code in (401, 403)


async def test_code_links_account(client, consume):
    headers = await auth_headers(client)
    me = await get_me(client, headers)
    assert me["telegram_linked"] is False

    code = await request_code(client, headers)
    assert str(await consume(code)) == me["id"]
    assert (await get_me(client, headers))["telegram_linked"] is True


async def test_new_code_replaces_previous(client, consume):
    headers = await auth_headers(client)
    old = await request_code(client, headers)
    new = await request_code(client, headers)
    assert await consume(old) is None
    assert await consume(new) is not None


async def test_delete_unlinks(client, consume):
    headers = await auth_headers(client)
    await consume(await request_code(client, headers))

    resp = await client.delete(LINK_URL, headers=headers)
    assert resp.status_code == 204
    assert (await get_me(client, headers))["telegram_linked"] is False


async def test_delete_without_link_succeeds(client):
    headers = await auth_headers(client)
    assert (await client.delete(LINK_URL, headers=headers)).status_code == 204


async def test_users_do_not_affect_each_other(client, consume):
    a = await auth_headers(client, "a@example.com")
    b = await auth_headers(client, "b@example.com")

    # A's requests leave B's outstanding code valid, and A's code links only A
    b_code = await request_code(client, b)
    a_code = await request_code(client, a)
    await consume(a_code)
    assert (await get_me(client, b))["telegram_linked"] is False

    assert str(await consume(b_code)) == (await get_me(client, b))["id"]
    await client.delete(LINK_URL, headers=a)
    assert (await get_me(client, a))["telegram_linked"] is False
    assert (await get_me(client, b))["telegram_linked"] is True


@pytest.mark.parametrize("username", [None, ""])
async def test_link_is_null_without_bot_username(client, monkeypatch, username):
    monkeypatch.setattr(settings, "telegram_bot_username", username)
    headers = await auth_headers(client)
    body = (await client.post(LINK_CODE_URL, headers=headers)).json()
    assert body["link"] is None
    assert body["expires_in_seconds"] == settings.telegram_link_code_ttl_seconds


async def test_link_contains_code(client, monkeypatch):
    monkeypatch.setattr(settings, "telegram_bot_username", "pagewatch_bot")
    headers = await auth_headers(client)
    body = (await client.post(LINK_CODE_URL, headers=headers)).json()
    assert body["link"] == f"https://t.me/pagewatch_bot?start={body['code']}"


async def test_chat_id_is_never_returned(client, consume):
    registered = await register(client)
    token = (await login(client)).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    await consume(await request_code(client, headers))

    responses = [
        registered,
        await client.get(ME_URL, headers=headers),
        await client.patch(ME_URL, json={"language": "uk"}, headers=headers),
        await client.post(LINK_CODE_URL, headers=headers),
        await client.delete(LINK_URL, headers=headers),
    ]
    for resp in responses:
        assert resp.is_success
        assert "telegram_chat_id" not in resp.text
        assert str(CHAT_ID) not in resp.text
