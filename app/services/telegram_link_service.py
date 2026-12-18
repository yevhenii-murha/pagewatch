import hashlib
import secrets
import uuid
from datetime import timedelta

from sqlalchemy import delete, func, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.telegram_link_code import TelegramLinkCode
from app.models.user import User


def _hash_code(code: str) -> str:
    # A fast hash is enough: the code is 128 random bits, so it cannot be guessed
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


async def create_link_code(session: AsyncSession, user_id: uuid.UUID) -> str:
    """Return a new code, the only time it is available in plain text."""
    code = secrets.token_urlsafe(16)
    await session.execute(
        delete(TelegramLinkCode).where(
            TelegramLinkCode.user_id == user_id,
            TelegramLinkCode.used_at.is_(None),
        )
    )
    ttl = timedelta(seconds=settings.telegram_link_code_ttl_seconds)
    session.add(
        TelegramLinkCode(
            user_id=user_id,
            code_hash=_hash_code(code),
            # The database clock, the same one that consume_link_code checks
            expires_at=func.now() + ttl,
        )
    )
    await session.commit()
    return code


async def consume_link_code(
    session: AsyncSession, code: str, chat_id: int
) -> uuid.UUID | None:
    """Link the chat to the code's owner, or return None if the code is not valid.

    The reason (unknown, expired, already used) is deliberately not reported.
    """
    # A single UPDATE, so of two parallel calls only one can use the code
    user_id = await session.scalar(
        update(TelegramLinkCode)
        .where(
            TelegramLinkCode.code_hash == _hash_code(code),
            TelegramLinkCode.used_at.is_(None),
            TelegramLinkCode.expires_at > func.now(),
        )
        .values(used_at=func.now())
        .returning(TelegramLinkCode.user_id)
        .execution_options(synchronize_session=False)
    )
    if user_id is None:
        return None
    await session.execute(
        update(User).where(User.id == user_id).values(telegram_chat_id=chat_id)
    )
    await session.commit()
    return user_id


async def unlink(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(
        update(User).where(User.id == user_id).values(telegram_chat_id=None)
    )
    await session.commit()
