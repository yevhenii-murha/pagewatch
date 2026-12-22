import logging
import re

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import settings
from app.core.i18n import MESSAGES, SUPPORTED_LANGUAGES
from app.models.notification import Notification
from app.models.telegram_link_code import TelegramLinkCode
from app.models.user import User
from app.services.notification_service import dispatch_change, retry_pending
from app.services.notifier.base import NotificationError
from app.services.telegram_bot import handle_update
from tests.integration.test_notification_service import (
    FakeNotifier,
    all_notifications,
    make_due,
)
from tests.integration.test_web import EMAIL, csrf, set_cookie_headers, signed_in
from tests.integration.test_web_changes import add_changes
from tests.integration.test_web_monitors import assert_html, create, post

CHAT_ID = 5_000_000_000
OTHER_EMAIL = "other-web@example.com"
CODE_PATH = "/settings/telegram/code"
UNLINK_PATH = "/settings/telegram/unlink"
API_CODE_PATH = "/api/v1/telegram/link-code"
GET_PAGES = ["/settings", UNLINK_PATH]
POST_ACTIONS = ["/settings/language", CODE_PATH, UNLINK_PATH]


@pytest.fixture(autouse=True)
def web_settings(monkeypatch):
    """Independent of the developer's .env."""
    monkeypatch.setattr(settings, "cookie_secure", False)
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_link_code_attempts", 5)
    monkeypatch.setattr(settings, "telegram_link_code_ttl_seconds", 600)
    monkeypatch.setattr(settings, "telegram_bot_username", None)
    monkeypatch.setattr(settings, "telegram_bot_token", "")


@pytest.fixture
def db(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_user(db, email=EMAIL) -> User:
    async with db() as s:
        return (await s.execute(select(User).where(User.email == email))).scalar_one()


async def link(db, email=EMAIL, chat_id=CHAT_ID) -> None:
    async with db() as s:
        await s.execute(
            update(User).where(User.email == email).values(telegram_chat_id=chat_id)
        )
        await s.commit()


async def stored_codes(db) -> list[TelegramLinkCode]:
    async with db() as s:
        return list((await s.scalars(select(TelegramLinkCode))).all())


def shown_code(resp) -> str:
    [code] = re.findall(r"/start ([A-Za-z0-9_-]{22})<", resp.text)
    return code


# Access


@pytest.mark.parametrize("path", GET_PAGES)
async def test_page_requires_session(client, path):
    resp = await client.get(path)
    assert resp.status_code == 303
    assert resp.headers["location"] == f"/login?next={path}"


@pytest.mark.parametrize("path", POST_ACTIONS)
async def test_action_requires_session(client, db, path):
    resp = await post(client, path, {"language": "uk"})
    assert resp.status_code == 303
    assert resp.headers["location"] == f"/login?next={path}"
    assert await stored_codes(db) == []


@pytest.mark.parametrize("path", ["/settings/language", CODE_PATH])
async def test_action_url_opened_after_login_leads_to_settings(client, path):
    await signed_in(client)
    resp = await client.get(path)
    assert (resp.status_code, resp.headers["location"]) == (303, "/settings")


@pytest.mark.parametrize("path", POST_ACTIONS)
async def test_action_without_csrf_is_rejected(client, db, path):
    await signed_in(client)
    await link(db)
    resp = await post(client, path, {"language": "uk"}, with_csrf=False)
    assert_html(resp, 403)
    user = await get_user(db)
    assert (user.language, user.telegram_chat_id) == ("en", CHAT_ID)
    assert await stored_codes(db) == []


async def test_header_links_to_settings_only_when_signed_in(client):
    assert 'href="/settings"' not in (await client.get("/login")).text
    await signed_in(client)
    page = await client.get("/monitors")
    assert re.search(r'<a href="/settings">.*</svg>Settings</a>', page.text)
    # The tab of the page that is open is marked, and only it
    page = await client.get("/settings")
    assert '<a href="/settings" aria-current="page">' in page.text
    assert page.text.count("aria-current") == 1


# Language


async def test_change_language_and_back(client, db):
    await signed_in(client)
    page = await client.get("/settings")
    assert '<option value="en" lang="en" selected>English</option>' in page.text
    assert "already saved are not translated" in page.text

    resp = await post(client, "/settings/language", {"language": "uk"})
    assert (resp.status_code, resp.headers["location"]) == (303, "/settings")
    page = await client.get("/settings")
    assert '<html lang="uk">' in page.text
    assert "<h1>Налаштування</h1>" in page.text
    assert '<option value="uk" lang="uk" selected>Українська</option>' in page.text
    assert "Уже збережені підсумки не перекладаються" in page.text

    await post(client, "/settings/language", {"language": "en"})
    assert '<html lang="en">' in (await client.get("/settings")).text


@pytest.mark.parametrize("data", [{"language": v} for v in ("de", "EN", "", "<b>")])
async def test_unsupported_language_is_rejected(client, db, data):
    await signed_in(client)
    resp = await post(client, "/settings/language", data)
    assert_html(resp, 422)
    assert "Choose one of the languages in the list." in resp.text
    assert "<b>" not in resp.text
    assert (await get_user(db)).language == "en"


async def test_missing_language_is_rejected(client, db):
    await signed_in(client)
    assert_html(await post(client, "/settings/language"), 422)
    assert (await get_user(db)).language == "en"


async def test_language_changes_only_for_current_user(client, db):
    await signed_in(client, OTHER_EMAIL)
    await signed_in(client)
    await post(client, "/settings/language", {"language": "uk"})
    assert (await get_user(db)).language == "uk"
    assert (await get_user(db, OTHER_EMAIL)).language == "en"


def test_every_language_has_a_name():
    for table in MESSAGES.values():
        assert all(f"web_language_name_{lang}" in table for lang in SUPPORTED_LANGUAGES)


# Link code


async def test_code_from_page_links_account(client, db):
    await signed_in(client)
    page = await client.get("/settings")
    assert "Telegram is not linked." in page.text
    assert "</svg>Not linked</span>" in page.text
    assert UNLINK_PATH not in page.text

    resp = await post(client, CODE_PATH)
    assert_html(resp, 200)
    assert "valid for 10 min" in resp.text
    assert resp.headers["cache-control"] == "no-store"

    # The page's instruction is exactly what the bot understands
    bot = FakeNotifier()
    message = {
        "chat": {"id": CHAT_ID, "type": "private"},
        "text": f"/start {shown_code(resp)}",
    }
    await handle_update(db, bot, {"message": message})
    assert "Your account is linked." in bot.calls[0][1]

    page = await client.get("/settings")
    assert "Telegram is linked." in page.text
    assert "</svg>Linked</span>" in page.text
    assert f'href="{UNLINK_PATH}"' in page.text
    assert str(CHAT_ID) not in page.text


async def test_code_is_shown_once_and_only_in_the_body(client, db, monkeypatch, caplog):
    monkeypatch.setattr(settings, "telegram_bot_username", "pagewatch_bot")
    await signed_in(client)
    caplog.set_level(logging.DEBUG)
    resp = await post(client, CODE_PATH)
    code = shown_code(resp)

    assert caplog.records  # the capture works, so the next check means something
    assert code not in caplog.text
    assert all(code not in value for value in resp.headers.values())
    assert set_cookie_headers(resp) == {}
    assert all(code not in value for value in client.cookies.values())
    # A link to the bot, but without the code in it
    assert 'href="https://t.me/pagewatch_bot"' in resp.text
    assert resp.text.count(code) == 1
    assert code not in (await client.get("/settings")).text


async def test_code_rate_limit_is_html(client, db, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_link_code_attempts", 2)
    await signed_in(client)
    for _ in range(2):
        assert (await post(client, CODE_PATH)).status_code == 200
    [before] = await stored_codes(db)

    resp = await post(client, CODE_PATH)
    assert_html(resp, 429)
    assert int(resp.headers["Retry-After"]) >= 1
    assert "Too many attempts" in resp.text
    # The last code still works: a refused request does not replace it
    [after] = await stored_codes(db)
    assert after.code_hash == before.code_hash


@pytest.mark.parametrize("first", ["web", "api"])
async def test_web_and_api_share_the_code_limit(client, monkeypatch, first):
    monkeypatch.setattr(settings, "rate_limit_link_code_attempts", 1)
    await signed_in(client)
    bearer = {"Authorization": f"Bearer {client.cookies['pw_session']}"}

    async def via_web():
        return await post(client, CODE_PATH)

    async def via_api():
        return await client.post(API_CODE_PATH, headers=bearer)

    order = [via_web, via_api] if first == "web" else [via_api, via_web]
    assert [(await attempt()).status_code for attempt in order] == [200, 429]


async def test_code_limit_is_per_user(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_link_code_attempts", 1)
    for email in (EMAIL, OTHER_EMAIL):
        await signed_in(client, email)
        assert (await post(client, CODE_PATH)).status_code == 200


# Unlink


async def test_unlink_asks_first(client, db):
    await signed_in(client)
    await link(db)
    page = await client.get(UNLINK_PATH)
    assert_html(page, 200)
    assert "Unlink Telegram from your account?" in page.text
    assert str(CHAT_ID) not in page.text
    assert (await get_user(db)).telegram_chat_id == CHAT_ID


async def test_unlink_affects_only_current_user(client, db):
    await signed_in(client, OTHER_EMAIL)
    await signed_in(client)
    # One chat may serve several accounts
    await link(db)
    await link(db, OTHER_EMAIL)

    resp = await post(client, UNLINK_PATH)
    assert (resp.status_code, resp.headers["location"]) == (303, "/settings")
    assert (await get_user(db)).telegram_chat_id is None
    assert (await get_user(db, OTHER_EMAIL)).telegram_chat_id == CHAT_ID
    assert "Telegram is not linked." in (await client.get("/settings")).text


async def test_unlink_without_link_is_harmless(client):
    await signed_in(client)
    for resp in (await client.get(UNLINK_PATH), await post(client, UNLINK_PATH)):
        assert (resp.status_code, resp.headers["location"]) == (303, "/settings")


async def test_unlink_stops_new_and_pending_notifications(client, db):
    await signed_in(client, OTHER_EMAIL)
    other_monitor = await create(client)
    await signed_in(client)
    monitor = await create(client)
    await link(db)
    await link(db, OTHER_EMAIL, CHAT_ID + 1)
    failing = FakeNotifier(NotificationError("boom"))
    for monitor_id in (monitor, other_monitor):
        [change_id] = await add_changes(db, monitor_id)
        async with db() as s:
            await dispatch_change(s, change_id, failing)
    await make_due(db)

    await post(client, UNLINK_PATH)

    fake = FakeNotifier()
    async with db() as s:
        await retry_pending(s, fake)
    # The other user's notification behind it in the queue is delivered
    assert [chat_id for chat_id, _ in fake.calls] == [CHAT_ID + 1]
    user_id = (await get_user(db)).id
    statuses = {n.user_id == user_id: n.status for n in await all_notifications(db)}
    assert statuses == {True: "failed", False: "sent"}

    # A change found later creates no notification at all
    [change_id] = await add_changes(db, monitor)
    async with db() as s:
        await dispatch_change(s, change_id, fake)
    assert len(fake.calls) == 1
    assert len(await all_notifications(db)) == 2


async def test_unlink_during_a_batch_stops_the_rest_of_it(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    await link(db)
    for change_id in await add_changes(db, monitor_id, count=3):
        async with db() as s:
            await dispatch_change(s, change_id, FakeNotifier(NotificationError("boom")))
    await make_due(db)
    token = await csrf(client)

    class UnlinksAfterFirst(FakeNotifier):
        async def send(self, chat_id: int, text: str) -> None:
            await super().send(chat_id, text)
            if len(self.calls) == 1:
                await client.post(UNLINK_PATH, data={"csrf_token": token})

    fake = UnlinksAfterFirst()
    async with db() as s:
        # One session for the whole batch, as in the worker
        await retry_pending(s, fake)
    assert len(fake.calls) == 1
    async with db() as s:
        statuses = (await s.scalars(select(Notification.status))).all()
    assert sorted(statuses) == ["failed", "failed", "sent"]
