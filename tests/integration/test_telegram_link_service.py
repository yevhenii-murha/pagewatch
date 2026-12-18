import asyncio
import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import settings
from app.models.telegram_link_code import TelegramLinkCode
from app.models.user import User
from app.services.telegram_link_service import (
    consume_link_code,
    create_link_code,
    unlink,
)

CHAT_ID = 5_000_000_000  # does not fit in 32 bits, like many real chat IDs


@pytest.fixture
async def maker(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def session(maker):
    async with maker() as s:
        yield s


async def make_user(session, email="u@example.com", chat_id=None) -> uuid.UUID:
    user = User(email=email, password_hash="x", telegram_chat_id=chat_id)
    session.add(user)
    await session.commit()
    return user.id


async def stored_chat_id(maker, user_id) -> int | None:
    # A separate session, so only committed state is visible
    async with maker() as s:
        return await s.scalar(select(User.telegram_chat_id).where(User.id == user_id))


async def stored_codes(maker) -> list[TelegramLinkCode]:
    async with maker() as s:
        return list((await s.scalars(select(TelegramLinkCode))).all())


async def test_code_links_chat(maker, session):
    user_id = await make_user(session)
    other_id = await make_user(session, "other@example.com")
    code = await create_link_code(session, user_id)

    assert await consume_link_code(session, code, CHAT_ID) == user_id

    assert await stored_chat_id(maker, user_id) == CHAT_ID
    assert await stored_chat_id(maker, other_id) is None
    [row] = await stored_codes(maker)
    assert row.used_at is not None


async def test_code_works_only_once(maker, session):
    user_id = await make_user(session)
    code = await create_link_code(session, user_id)
    assert await consume_link_code(session, code, CHAT_ID) == user_id
    assert await consume_link_code(session, code, CHAT_ID + 1) is None
    assert await stored_chat_id(maker, user_id) == CHAT_ID


async def test_expired_code_is_rejected(maker, session):
    user_id = await make_user(session)
    code = await create_link_code(session, user_id)
    past = datetime.now(UTC) - timedelta(minutes=1)
    await session.execute(update(TelegramLinkCode).values(expires_at=past))
    await session.commit()

    assert await consume_link_code(session, code, CHAT_ID) is None
    assert await stored_chat_id(maker, user_id) is None


async def test_unknown_code_is_rejected(maker, session):
    user_id = await make_user(session)
    await create_link_code(session, user_id)
    assert await consume_link_code(session, "unknown", CHAT_ID) is None
    assert await stored_chat_id(maker, user_id) is None


async def test_new_code_replaces_previous(session):
    user_id = await make_user(session)
    other_id = await make_user(session, "other@example.com")
    other_code = await create_link_code(session, other_id)
    old = await create_link_code(session, user_id)
    new = await create_link_code(session, user_id)

    assert await consume_link_code(session, old, CHAT_ID) is None
    assert await consume_link_code(session, new, CHAT_ID) == user_id
    # Another user's code is not affected, and one chat may serve several accounts
    assert await consume_link_code(session, other_code, CHAT_ID) == other_id


async def test_only_hash_is_stored(maker, session):
    user_id = await make_user(session)
    code = await create_link_code(session, user_id)
    [row] = await stored_codes(maker)
    assert row.code_hash == hashlib.sha256(code.encode()).hexdigest()
    values = [str(getattr(row, c.key)) for c in TelegramLinkCode.__table__.columns]
    assert not any(code in value for value in values)


async def test_code_expires_after_ttl(maker, session, monkeypatch):
    monkeypatch.setattr(settings, "telegram_link_code_ttl_seconds", 90)
    await create_link_code(session, await make_user(session))
    [row] = await stored_codes(maker)
    assert row.expires_at - row.created_at == timedelta(seconds=90)


async def test_parallel_consume_succeeds_once(maker, session):
    user_id = await make_user(session)
    code = await create_link_code(session, user_id)
    chats = [CHAT_ID, CHAT_ID + 1]

    async with maker() as s1, maker() as s2:
        results = await asyncio.gather(
            consume_link_code(s1, code, chats[0]),
            consume_link_code(s2, code, chats[1]),
        )

    assert sorted(results, key=lambda r: r is None) == [user_id, None]
    winner = chats[results.index(user_id)]
    assert await stored_chat_id(maker, user_id) == winner


async def test_unlink(maker, session):
    user_id = await make_user(session, chat_id=CHAT_ID)
    other_id = await make_user(session, "other@example.com", chat_id=CHAT_ID)
    await unlink(session, user_id)
    assert await stored_chat_id(maker, user_id) is None
    assert await stored_chat_id(maker, other_id) == CHAT_ID
