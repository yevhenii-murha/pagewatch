import logging
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.i18n import translate
from app.models.telegram_link_code import TelegramLinkCode
from app.models.user import User
from app.services import telegram_bot
from app.services.notifier.base import NotificationError
from app.services.telegram_bot import handle_update
from app.services.telegram_link_service import create_link_code

CHAT_ID = 5_000_000_000


class FakeNotifier:
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.calls: list[tuple[int, str]] = []

    async def send(self, chat_id: int, text: str) -> None:
        self.calls.append((chat_id, text))
        if self.error is not None:
            raise self.error


@pytest.fixture
async def maker(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def notifier():
    return FakeNotifier()


async def make_code(maker, language="en") -> str:
    async with maker() as s:
        user = User(email="u@example.com", password_hash="x", language=language)
        s.add(user)
        await s.commit()
        return await create_link_code(s, user.id)


async def stored_chat_id(maker) -> int | None:
    async with maker() as s:
        return await s.scalar(select(User.telegram_chat_id))


def message(text, chat_type="private", language_code="en"):
    return {
        "update_id": 1,
        "message": {
            "message_id": 1,
            "from": {"id": CHAT_ID, "is_bot": False, "language_code": language_code},
            "chat": {"id": CHAT_ID, "type": chat_type},
            "text": text,
        },
    }


def reply(key, language):
    return [(CHAT_ID, translate(key, language))]


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_valid_code_links_and_replies_in_user_language(maker, notifier, language):
    code = await make_code(maker, language)
    # The account's language wins over the Telegram client's
    await handle_update(maker, notifier, message(f"/start {code}", language_code="de"))
    assert await stored_chat_id(maker) == CHAT_ID
    assert notifier.calls == reply("bot_linked", language)


async def test_payload_whitespace_is_trimmed(maker, notifier):
    code = await make_code(maker)
    await handle_update(maker, notifier, message(f"/start   {code}  "))
    assert await stored_chat_id(maker) == CHAT_ID


async def test_command_addressed_to_bot_is_accepted(maker, notifier):
    code = await make_code(maker)
    await handle_update(maker, notifier, message(f"/start@PagewatchBot {code}"))
    assert await stored_chat_id(maker) == CHAT_ID


@pytest.mark.parametrize(
    ("language_code", "language"),
    [("uk", "uk"), ("uk-UA", "uk"), ("en", "en"), ("de", "en"), (None, "en")],
)
async def test_invalid_code_replies_in_sender_language(
    maker, notifier, language_code, language
):
    await make_code(maker)
    await handle_update(
        maker, notifier, message("/start unknown", language_code=language_code)
    )
    assert await stored_chat_id(maker) is None
    assert notifier.calls == reply("bot_invalid_code", language)


async def test_sender_without_from_gets_english(maker, notifier):
    update_ = message("/start unknown")
    del update_["message"]["from"]
    await handle_update(maker, notifier, update_)
    assert notifier.calls == reply("bot_invalid_code", "en")


async def test_expired_code_is_rejected(maker, notifier):
    code = await make_code(maker)
    async with maker() as s:
        past = datetime.now(UTC) - timedelta(minutes=1)
        await s.execute(update(TelegramLinkCode).values(expires_at=past))
        await s.commit()
    await handle_update(maker, notifier, message(f"/start {code}"))
    assert await stored_chat_id(maker) is None
    assert notifier.calls == reply("bot_invalid_code", "en")


@pytest.mark.parametrize(
    "payload",
    [
        "a" * 65,  # too long
        "abc def",  # a space inside
        "abc'; DROP TABLE users;--",
        "код",  # non-ASCII letters
        "abc/def",
    ],
)
async def test_malformed_payload_never_reaches_database(
    maker, notifier, monkeypatch, payload
):
    async def must_not_be_called(*args):
        raise AssertionError("consume_link_code was called")

    monkeypatch.setattr(telegram_bot, "consume_link_code", must_not_be_called)
    await handle_update(maker, notifier, message(f"/start {payload}"))
    assert notifier.calls == reply("bot_invalid_code", "en")


async def test_payload_of_max_length_reaches_database(maker, notifier, monkeypatch):
    seen = []

    async def fake_consume(session, code, chat_id):
        seen.append(code)

    monkeypatch.setattr(telegram_bot, "consume_link_code", fake_consume)
    await handle_update(maker, notifier, message("/start " + "a" * 64))
    assert seen == ["a" * 64]


@pytest.mark.parametrize("chat_type", ["group", "supergroup", "channel"])
async def test_non_private_chat_is_ignored(maker, notifier, chat_type):
    code = await make_code(maker)
    await handle_update(maker, notifier, message(f"/start {code}", chat_type))
    assert notifier.calls == []
    assert await stored_chat_id(maker) is None


@pytest.mark.parametrize("text", ["hello", "/help", "/startabc", "start abc", None])
async def test_other_messages_are_ignored(maker, notifier, text):
    await handle_update(maker, notifier, message(text))
    assert notifier.calls == []


@pytest.mark.parametrize(
    "update_",
    [
        {"update_id": 1},
        {"update_id": 1, "edited_message": message("/start x")["message"]},
        {"update_id": 1, "callback_query": {"id": "1"}},
    ],
)
async def test_other_update_types_are_ignored(maker, notifier, update_):
    await handle_update(maker, notifier, update_)
    assert notifier.calls == []


@pytest.mark.parametrize("text", ["/start", "/start   "])
async def test_start_without_code_gives_help(maker, notifier, text):
    await handle_update(maker, notifier, message(text, language_code="uk"))
    assert notifier.calls == reply("bot_start_help", "uk")


@pytest.mark.parametrize("error", [NotificationError("boom"), RuntimeError("boom")])
async def test_send_failure_is_swallowed(maker, caplog, error):
    code = await make_code(maker)
    await handle_update(maker, FakeNotifier(error), message(f"/start {code}"))
    # The link is committed before the reply, so it survives a failed reply
    assert await stored_chat_id(maker) == CHAT_ID
    assert type(error).__name__ in caplog.text
    assert "boom" not in caplog.text


async def test_code_is_never_logged(maker, notifier, caplog):
    caplog.set_level(logging.DEBUG)
    code = await make_code(maker)
    failing = FakeNotifier(RuntimeError(code))
    for text in (f"/start {code}", f"/start {code}", "/start " + "x" * 70):
        await handle_update(maker, failing, message(text))
    assert len(failing.calls) == 3
    assert caplog.records
    assert code not in caplog.text
    assert "x" * 70 not in caplog.text
