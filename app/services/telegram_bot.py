import logging
import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.i18n import DEFAULT_LANGUAGE, translate
from app.models.user import User
from app.services.notifier.base import Notifier
from app.services.telegram_link_service import consume_link_code

logger = logging.getLogger("pagewatch.bot")

# Codes come from secrets.token_urlsafe(16): 22 URL-safe characters. Anything that
# cannot be a code is rejected before it reaches the database.
MAX_CODE_LENGTH = 64
CODE_PATTERN = re.compile(r"[A-Za-z0-9_-]+")


async def handle_update(
    session_maker: async_sessionmaker[AsyncSession],
    notifier: Notifier,
    update: dict[str, Any],
) -> None:
    """Answer /start <code> in a private chat; ignore everything else."""
    message = update.get("message")
    if not isinstance(message, dict):
        return
    chat = message.get("chat") or {}
    text = message.get("text")
    if chat.get("type") != "private" or not isinstance(text, str):
        return
    command, _, payload = text.partition(" ")
    # "/start@SomeBot" is how Telegram addresses a command to a specific bot
    if command != "/start" and not command.startswith("/start@"):
        return

    chat_id = chat["id"]
    payload = payload.strip()
    if not payload:
        await _reply(notifier, chat_id, "bot_start_help", _sender_language(message))
        return

    language = None
    if len(payload) <= MAX_CODE_LENGTH and CODE_PATTERN.fullmatch(payload):
        async with session_maker() as session:
            user_id = await consume_link_code(session, payload, chat_id)
            if user_id is not None:
                user = await session.get(User, user_id)
                language = user.language if user else DEFAULT_LANGUAGE

    if language is None:
        logger.info("rejected a Telegram link code")
        await _reply(notifier, chat_id, "bot_invalid_code", _sender_language(message))
    else:
        logger.info("linked Telegram for user %s", user_id)
        await _reply(notifier, chat_id, "bot_linked", language)


def _sender_language(message: dict[str, Any]) -> str:
    # Telegram sends an IETF tag such as "uk" or "en-US"; only Ukrainian is mapped
    code = (message.get("from") or {}).get("language_code") or ""
    return "uk" if code.split("-")[0].lower() == "uk" else "en"


async def _reply(notifier: Notifier, chat_id: int, key: str, language: str) -> None:
    try:
        await notifier.send(chat_id, translate(key, language))
    except Exception as e:
        # Only the type: the bot's reply is not worth risking a leak through the text
        logger.warning("bot reply failed: %s", type(e).__name__)
