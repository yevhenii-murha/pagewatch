import json
import logging
import os
import subprocess
import sys

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.bot import runner
from app.bot.runner import (
    BACKOFF_MAX_SECONDS,
    CONFLICT_PAUSE_SECONDS,
    RATE_LIMIT_DEFAULT_SECONDS,
    InvalidBotTokenError,
    PollError,
    main,
    poll_once,
    run_forever,
)
from app.core.config import settings
from app.models.user import User
from app.services.notifier.telegram import TelegramNotifier
from app.services.telegram_link_service import create_link_code

TOKEN = "123456:SECRET-token"
API_BASE = "https://telegram.test"
GET_UPDATES = f"{API_BASE}/bot{TOKEN}/getUpdates"
CHAT_ID = 5_000_000_000


class StopLoop(BaseException):
    """Ends run_forever from a test; a BaseException, so the loop cannot catch it."""


class FakeNotifier:
    def __init__(self):
        self.calls: list[tuple[int, str]] = []

    async def send(self, chat_id: int, text: str) -> None:
        self.calls.append((chat_id, text))


class FakeSleep:
    def __init__(self, stop_after: int):
        self.pauses: list[float] = []
        self.stop_after = stop_after

    async def __call__(self, seconds: float) -> None:
        self.pauses.append(seconds)
        if len(self.pauses) >= self.stop_after:
            raise StopLoop


@pytest.fixture(autouse=True)
def fake_api(monkeypatch):
    """Never reach the real Telegram, whatever the developer's .env holds."""
    monkeypatch.setattr(settings, "telegram_api_base", API_BASE)
    monkeypatch.setattr(settings, "telegram_bot_token", TOKEN)


@pytest.fixture
async def maker(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def handled(monkeypatch):
    """Replace the real handler; record update IDs, fail on ID 13."""
    seen: list[int] = []

    async def fake_handle(session_maker, notifier, update):
        seen.append(update["update_id"])
        if update["update_id"] == 13:
            raise RuntimeError("poisoned update")

    monkeypatch.setattr(runner, "handle_update", fake_handle)
    return seen


def updates_response(*update_ids):
    return httpx.Response(
        200, json={"ok": True, "result": [{"update_id": i} for i in update_ids]}
    )


class Api:
    """A MockTransport handler that answers getUpdates from a script."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        response = self.responses.pop(0) if self.responses else updates_response()
        if isinstance(response, Exception):
            raise response
        return response

    def offsets(self) -> list[int]:
        return [json.loads(r.content)["offset"] for r in self.requests]

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


async def poll(api, maker, offset=0, notifier=None):
    async with api.client() as client:
        return await poll_once(client, TOKEN, maker, notifier or FakeNotifier(), offset)


async def run(api, maker, stop_after):
    sleep = FakeSleep(stop_after)
    async with api.client() as client:
        with pytest.raises(StopLoop):
            await run_forever(client, TOKEN, maker, FakeNotifier(), sleep)
    return sleep.pauses


async def test_updates_are_handled_and_offset_grows(maker, handled):
    api = Api(updates_response(5, 6, 7))
    assert await poll(api, maker, offset=5) == 8
    assert handled == [5, 6, 7]

    [request] = api.requests
    assert request.method == "POST"
    assert str(request.url) == GET_UPDATES
    assert json.loads(request.content) == {
        "offset": 5,
        "timeout": 30,
        "allowed_updates": ["message"],
    }


async def test_empty_batch_keeps_offset(maker, handled):
    assert await poll(Api(updates_response()), maker, offset=9) == 9


async def test_next_request_uses_new_offset(maker, handled):
    api = Api(updates_response(1, 2), updates_response(3), httpx.Response(500))
    await run(api, maker, stop_after=1)
    assert api.offsets() == [0, 3, 4]
    assert handled == [1, 2, 3]


async def test_failing_update_does_not_stop_others(maker, handled, caplog):
    api = Api(updates_response(12, 13, 14))
    assert await poll(api, maker) == 15
    assert handled == [12, 13, 14]
    assert "update 13 failed: RuntimeError" in caplog.text
    assert "poisoned update" not in caplog.text


async def test_update_without_id_is_skipped(maker, handled):
    response = httpx.Response(
        200, json={"ok": True, "result": [{"message": {}}, {"update_id": 3}]}
    )
    assert await poll(Api(response), maker) == 4
    assert handled == [3]


@pytest.mark.parametrize("status", [401, 404])
async def test_rejected_token_stops_the_bot(maker, handled, caplog, status):
    api = Api(httpx.Response(status))
    async with api.client() as client:
        assert await main(maker, client, FakeSleep(stop_after=1)) == 1
    assert "token is invalid" in caplog.text
    assert len(api.requests) == 1


async def test_missing_token_exits_with_error(maker, monkeypatch, caplog):
    for token in ("", None):
        monkeypatch.setattr(settings, "telegram_bot_token", token)
        assert await main(maker) == 1
    assert "TELEGRAM_BOT_TOKEN is not set" in caplog.text


def test_module_exits_with_code_1_without_traceback():
    env = {**os.environ, "TELEGRAM_BOT_TOKEN": ""}
    result = subprocess.run(
        [sys.executable, "-m", "app.bot"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1
    assert "TELEGRAM_BOT_TOKEN is not set" in result.stderr
    assert "Traceback" not in result.stderr


async def test_conflict_pauses(maker, handled, caplog):
    pauses = await run(Api(httpx.Response(409)), maker, stop_after=1)
    assert pauses == [CONFLICT_PAUSE_SECONDS]
    assert "another bot process is polling, or a webhook is set" in caplog.text


@pytest.mark.parametrize(
    ("body", "pause"),
    [
        ({"ok": False, "parameters": {"retry_after": 17}}, 17),
        ({"ok": False}, RATE_LIMIT_DEFAULT_SECONDS),
        (None, RATE_LIMIT_DEFAULT_SECONDS),
    ],
)
async def test_rate_limit_pauses_for_retry_after(maker, handled, body, pause):
    response = httpx.Response(429, json=body) if body else httpx.Response(429)
    assert await run(Api(response), maker, stop_after=1) == [pause]


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("down"),
        httpx.ReadTimeout("slow"),
        httpx.Response(502, text="<html>Bad Gateway</html>"),
        httpx.Response(200, text="not json"),
    ],
)
async def test_failures_pause_instead_of_crashing(maker, handled, failure):
    api = Api(failure, updates_response(1))
    await run(api, maker, stop_after=1)
    assert len(api.requests) >= 1


async def test_backoff_doubles_up_to_max(maker, handled):
    api = Api(*[httpx.Response(500)] * 9)
    pauses = await run(api, maker, stop_after=9)
    assert pauses == [1, 2, 4, 8, 16, 32, 60, 60, 60]
    assert max(pauses) == BACKOFF_MAX_SECONDS


async def test_success_resets_backoff(maker, handled):
    failure = httpx.Response(500)
    api = Api(failure, failure, failure, updates_response(), failure)
    assert await run(api, maker, stop_after=4) == [1, 2, 4, 1]


async def test_network_error_hides_token():
    def handler(request):
        raise httpx.ConnectError(f"cannot reach {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(PollError) as exc_info:
            await poll_once(client, TOKEN, None, FakeNotifier(), 0)
    assert str(exc_info.value) == "network error: ConnectError"
    assert exc_info.value.__cause__ is None
    assert exc_info.value.__suppress_context__


async def test_invalid_token_error_hides_token(maker):
    async with Api(httpx.Response(401)).client() as client:
        with pytest.raises(InvalidBotTokenError) as exc_info:
            await poll_once(client, TOKEN, maker, FakeNotifier(), 0)
    assert TOKEN not in str(exc_info.value)


async def test_token_never_logged(maker, handled, caplog):
    caplog.set_level(logging.DEBUG)
    api = Api(
        updates_response(1, 13),
        httpx.ConnectError(f"cannot reach {GET_UPDATES}"),
        httpx.Response(500, text=TOKEN),
        httpx.Response(409),
        httpx.Response(401),
    )
    async with api.client() as client:
        assert await main(maker, client, FakeSleep(stop_after=10)) == 1

    assert "getUpdates" in caplog.text  # httpx did log the requests
    assert "/bot***/getUpdates" in caplog.text
    assert TOKEN not in caplog.text
    assert "SECRET" not in caplog.text


async def test_start_command_links_account_end_to_end(maker):
    async with maker() as s:
        user = User(email="u@example.com", password_hash="x")
        s.add(user)
        await s.commit()
        code = await create_link_code(s, user.id)

    update = {
        "update_id": 1,
        "message": {
            "message_id": 1,
            "from": {"id": CHAT_ID, "language_code": "en"},
            "chat": {"id": CHAT_ID, "type": "private"},
            "text": f"/start {code}",
        },
    }
    replies = []

    def handler(request):
        if request.url.path.endswith("/getUpdates"):
            return httpx.Response(200, json={"ok": True, "result": [update]})
        replies.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        notifier = TelegramNotifier(TOKEN, client, API_BASE)
        assert await poll_once(client, TOKEN, maker, notifier, 0) == 2

    async with maker() as s:
        assert await s.scalar(select(User.telegram_chat_id)) == CHAT_ID
    assert [r["chat_id"] for r in replies] == [CHAT_ID]
