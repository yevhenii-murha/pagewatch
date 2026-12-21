import logging
import re

import httpx

from app.core.config import settings
from app.services.notifier.base import NotificationError, PermanentNotificationError

TIMEOUT_SECONDS = 10.0

# Any Bot API method: sendMessage here, getUpdates in the bot process
_TOKEN_IN_URL = re.compile(r"/bot[^/\s]+/")


class _RedactTokenFilter(logging.Filter):
    """httpx logs every request URL at INFO, and ours contains the bot token."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = _TOKEN_IN_URL.sub("/bot***/", message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


logging.getLogger("httpx").addFilter(_RedactTokenFilter())


class TelegramNotifier:
    def __init__(
        self,
        token: str,
        client: httpx.AsyncClient | None = None,
        api_base: str = settings.telegram_api_base,
    ):
        self._url = f"{api_base.rstrip('/')}/bot{token}/sendMessage"
        self._client = client

    async def send(self, chat_id: int, text: str) -> None:
        if self._client is not None:
            await self._send(self._client, chat_id, text)
            return
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            await self._send(client, chat_id, text)

    async def _send(self, client: httpx.AsyncClient, chat_id: int, text: str) -> None:
        try:
            resp = await client.post(self._url, json={"chat_id": chat_id, "text": text})
        except httpx.HTTPError as e:
            # Only the type: the original message may contain the URL with the token
            raise NotificationError(f"Network error: {type(e).__name__}") from None

        if resp.is_success:
            return
        message = f"Telegram API returned HTTP {resp.status_code}"
        if resp.is_client_error and resp.status_code != 429:
            raise PermanentNotificationError(message)
        raise NotificationError(message)
