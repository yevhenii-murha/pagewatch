import asyncio
import logging
from collections.abc import Awaitable, Callable

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.db.session import async_session_maker
from app.services.notifier.base import Notifier

# Importing the notifier also installs the filter that hides the token in httpx logs
from app.services.notifier.telegram import TelegramNotifier
from app.services.telegram_bot import handle_update

logger = logging.getLogger("pagewatch.bot")

POLL_TIMEOUT_SECONDS = 30
# The request must outlive the long poll, or every quiet poll would end in a timeout
HTTP_TIMEOUT_SECONDS = POLL_TIMEOUT_SECONDS + 10
BACKOFF_START_SECONDS = 1.0
BACKOFF_MAX_SECONDS = 60.0
RATE_LIMIT_DEFAULT_SECONDS = 5.0
CONFLICT_PAUSE_SECONDS = 30.0

Sleep = Callable[[float], Awaitable[None]]


class InvalidBotTokenError(Exception):
    """Telegram rejected the token; retrying cannot help."""


class PollError(Exception):
    """getUpdates failed; the loop should pause and try again."""

    def __init__(self, message: str, pause: float | None = None):
        super().__init__(message)
        # None means: use the exponential backoff
        self.pause = pause


async def poll_once(
    client: httpx.AsyncClient,
    token: str,
    session_maker: async_sessionmaker[AsyncSession],
    notifier: Notifier,
    offset: int,
) -> int:
    """Fetch one batch of updates, handle them and return the next offset."""
    url = f"{settings.telegram_api_base.rstrip('/')}/bot{token}/getUpdates"
    try:
        resp = await client.post(
            url,
            json={
                "offset": offset,
                "timeout": POLL_TIMEOUT_SECONDS,
                "allowed_updates": ["message"],
            },
        )
    except httpx.HTTPError as e:
        # Only the type: the message may contain the URL with the token
        raise PollError(f"network error: {type(e).__name__}") from None

    if resp.status_code in (401, 404):
        # Telegram answers 404 to a malformed token, 401 to a revoked one
        raise InvalidBotTokenError(f"HTTP {resp.status_code}")
    if resp.status_code == 409:
        raise PollError(
            "conflict: another bot process is polling, or a webhook is set",
            CONFLICT_PAUSE_SECONDS,
        )
    if resp.status_code == 429:
        raise PollError("rate limited by Telegram", _retry_after(resp))
    if not resp.is_success:
        raise PollError(f"HTTP {resp.status_code}")
    try:
        updates = resp.json()["result"]
    except (ValueError, KeyError, TypeError):
        raise PollError("malformed getUpdates response") from None

    for update in updates:
        update_id = update.get("update_id") if isinstance(update, dict) else None
        if not isinstance(update_id, int):
            logger.warning("skipped an update without update_id")
            continue
        # Move past the update even if handling fails, so that a poisoned update
        # cannot block the bot: Telegram would send it again forever
        offset = max(offset, update_id + 1)
        try:
            await handle_update(session_maker, notifier, update)
        except Exception as e:
            logger.error("update %s failed: %s", update_id, type(e).__name__)
    return offset


def _retry_after(resp: httpx.Response) -> float:
    try:
        seconds = resp.json()["parameters"]["retry_after"]
    except (ValueError, KeyError, TypeError):
        return RATE_LIMIT_DEFAULT_SECONDS
    if isinstance(seconds, int | float) and seconds > 0:
        return float(seconds)
    return RATE_LIMIT_DEFAULT_SECONDS


async def run_forever(
    client: httpx.AsyncClient,
    token: str,
    session_maker: async_sessionmaker[AsyncSession],
    notifier: Notifier,
    sleep: Sleep = asyncio.sleep,
) -> None:
    """Poll until InvalidBotTokenError or cancellation."""
    offset = 0
    backoff = BACKOFF_START_SECONDS
    while True:
        try:
            offset = await poll_once(client, token, session_maker, notifier, offset)
        except PollError as e:
            if e.pause is None:
                pause = backoff
                backoff = min(backoff * 2, BACKOFF_MAX_SECONDS)
            else:
                pause = e.pause
            logger.warning("getUpdates failed (%s), retrying in %.0f s", e, pause)
            await sleep(pause)
        else:
            backoff = BACKOFF_START_SECONDS


async def main(
    session_maker: async_sessionmaker[AsyncSession] = async_session_maker,
    client: httpx.AsyncClient | None = None,
    sleep: Sleep = asyncio.sleep,
) -> int:
    """Run the bot; return the process exit code."""
    # An empty TELEGRAM_BOT_TOKEN= in .env arrives as "", not None
    token = settings.telegram_bot_token
    if not token:
        logger.error("TELEGRAM_BOT_TOKEN is not set in .env; the bot cannot start")
        return 1

    own_client = client is None
    if own_client:
        client = httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS)
    notifier = TelegramNotifier(token, client)
    logger.info("bot started")
    try:
        await run_forever(client, token, session_maker, notifier, sleep)
    except InvalidBotTokenError:
        logger.error("Telegram rejected TELEGRAM_BOT_TOKEN: the token is invalid")
        return 1
    finally:
        if own_client:
            await client.aclose()
    return 0
