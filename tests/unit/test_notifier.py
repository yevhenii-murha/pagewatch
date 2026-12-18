import json
import logging
import traceback

import httpx
import pytest

from app.services.notifier.base import NotificationError, PermanentNotificationError
from app.services.notifier.formatting import MAX_MESSAGE_LENGTH, build_change_message
from app.services.notifier.telegram import TelegramNotifier

TOKEN = "123456:SECRET-token"
API_BASE = "https://telegram.test"


async def send(handler):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await TelegramNotifier(TOKEN, client, API_BASE).send(42, "Привіт")


async def test_send_success():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    await send(handler)

    assert len(requests) == 1
    assert requests[0].method == "POST"
    assert str(requests[0].url) == f"{API_BASE}/bot{TOKEN}/sendMessage"
    assert json.loads(requests[0].content) == {"chat_id": 42, "text": "Привіт"}


@pytest.mark.parametrize("status", [429, 500])
async def test_temporary_http_errors(status):
    with pytest.raises(NotificationError, match=str(status)) as exc_info:
        await send(lambda request: httpx.Response(status))
    assert not isinstance(exc_info.value, PermanentNotificationError)


@pytest.mark.parametrize("status", [400, 403])
async def test_permanent_http_errors(status):
    with pytest.raises(PermanentNotificationError, match=str(status)) as exc_info:
        await send(lambda request: httpx.Response(status))
    assert TOKEN not in str(exc_info.value)


async def test_network_error_does_not_expose_token():
    def handler(request):
        raise httpx.ConnectError(f"cannot reach {request.url}")

    with pytest.raises(NotificationError, match="ConnectError") as exc_info:
        await send(handler)
    assert not isinstance(exc_info.value, PermanentNotificationError)
    assert TOKEN not in "".join(traceback.format_exception(exc_info.value))


async def test_token_is_redacted_in_httpx_logs(caplog):
    with caplog.at_level(logging.DEBUG):
        await send(lambda request: httpx.Response(200))
    assert "/bot***/sendMessage" in caplog.text
    assert TOKEN not in caplog.text


@pytest.mark.parametrize(
    ("language", "title"), [("en", "Change detected"), ("uk", "Виявлено зміну")]
)
def test_build_change_message(language, title):
    text = build_change_message("Shop", "https://example.com", "Price {up}", language)
    assert text == f"{title}: Shop\nhttps://example.com\n\nPrice {{up}}"


def test_build_change_message_truncates_long_text():
    text = build_change_message("Shop", "https://example.com", "x" * 5000, "en")
    assert len(text) == MAX_MESSAGE_LENGTH
    assert text.startswith("Change detected: Shop\nhttps://example.com\n\nxxx")
    assert text.endswith("x…")
