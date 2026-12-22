import json
import socket
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core import ssrf
from app.core.config import settings
from app.main import app
from app.models.monitor import Monitor
from app.models.user import User
from app.schemas.monitor import MonitorCreate, MonitorUpdate
from app.services.check_errors import CheckErrorCode
from app.services.check_service import CheckResult, check_monitor
from app.worker.runner import process_one
from tests.integration.test_monitors import auth_headers

URL = "http://8.8.8.8/secret-path?token=abc"
SELECTOR = ".price"
PAGE = f"<div class='{SELECTOR[1:]}'>100</div>"


@pytest.fixture
async def maker(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def session(maker):
    async with maker() as s:
        yield s


@pytest.fixture
async def monitor(session):
    user = User(email="u@example.com", password_hash="x")
    session.add(user)
    await session.flush()
    m = Monitor(user_id=user.id, name="m", url=URL, css_selector=SELECTOR)
    session.add(m)
    await session.commit()
    return m


def client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def respond(*args, **kwargs):
    return lambda request: httpx.Response(*args, **kwargs)


def redirect_to(location):
    return respond(302, headers={"Location": location})


def network_error(request):
    raise httpx.ConnectError(f"cannot reach {request.url}")


async def stored(maker, monitor_id) -> Monitor:
    # A separate session: shows only what was committed
    async with maker() as s:
        return await s.scalar(select(Monitor).where(Monitor.id == monitor_id))


async def check(session, monitor, handler) -> CheckResult:
    async with client(handler) as c:
        return await check_monitor(session, monitor, c)


def resolve_nothing(*args, **kwargs):
    raise socket.gaierror("no such host")


FETCH_FAILURES = [
    (network_error, CheckErrorCode.FETCH_FAILED),
    (respond(401, text=PAGE), CheckErrorCode.ACCESS_DENIED),
    (respond(403, text=PAGE), CheckErrorCode.ACCESS_DENIED),
    (respond(500, text=PAGE), CheckErrorCode.HTTP_ERROR),
    (respond(404, text=PAGE), CheckErrorCode.HTTP_ERROR),
    (respond(304), CheckErrorCode.HTTP_ERROR),
    (respond(300, headers={"Location": "http://8.8.8.8/"}), CheckErrorCode.HTTP_ERROR),
    (respond(302), CheckErrorCode.INVALID_REDIRECT),
    (redirect_to("http://10.0.0.1/admin"), CheckErrorCode.BLOCKED_URL),
    (redirect_to("http://8.8.8.8/loop"), CheckErrorCode.TOO_MANY_REDIRECTS),
    (respond(200, text="<div class='price'>" + "x" * 100 + "</div>"), "too_large"),
    (respond(200, text="<p>no price here</p>"), CheckErrorCode.SELECTOR_NOT_FOUND),
]


@pytest.mark.parametrize(("handler", "code"), FETCH_FAILURES)
async def test_failure_code_is_stored(
    maker, session, monitor, monkeypatch, handler, code
):
    monkeypatch.setattr(settings, "fetch_max_bytes", 50)
    assert await check(session, monitor, handler) == CheckResult.FAILED
    saved = await stored(maker, monitor.id)
    # Committed together with the failure counter
    assert (saved.last_error, saved.consecutive_failures) == (code, 1)


async def test_too_much_extracted_text(maker, session, monitor, monkeypatch):
    # A small page: only the nested matches make the text large
    monkeypatch.setattr(settings, "extract_max_chars", 1000)
    monitor.css_selector = "div"
    page = respond(200, text="<div>" * 50 + "x" * 50)
    assert await check(session, monitor, page) == CheckResult.FAILED
    saved = await stored(maker, monitor.id)
    assert (saved.last_error, saved.consecutive_failures) == ("too_large", 1)


async def test_blocked_monitor_url(maker, session, monitor):
    monitor.url = "http://127.0.0.1/"
    await check(session, monitor, respond(200, text=PAGE))
    assert (await stored(maker, monitor.id)).last_error == "blocked_url"


async def test_unresolvable_host(maker, session, monitor, monkeypatch):
    monkeypatch.setattr(ssrf.socket, "getaddrinfo", resolve_nothing)
    monitor.url = "http://no-such-host.invalid/"
    await check(session, monitor, respond(200, text=PAGE))
    assert (await stored(maker, monitor.id)).last_error == "dns_failed"


async def test_invalid_selector(maker, session, monitor):
    monitor.css_selector = "div["
    await check(session, monitor, respond(200, text=PAGE))
    assert (await stored(maker, monitor.id)).last_error == "invalid_selector"


async def test_invalid_pattern(maker, session, monitor):
    # Patterns are validated on save, so only old or hand-edited rows get here
    monitor.ignore_patterns = ["("]
    await check(session, monitor, respond(200, text=PAGE))  # baseline, no diff yet
    changed = PAGE.replace("100", "200")
    assert await check(session, monitor, respond(200, text=changed)) == "failed"
    assert (await stored(maker, monitor.id)).last_error == "invalid_pattern"


async def test_invalid_pattern_after_baseline(maker, session, monitor):
    await check(session, monitor, respond(200, text=PAGE))
    monitor.ignore_patterns = ["("]
    changed = PAGE.replace("100", "200")
    # New patterns start a new baseline, which compares nothing
    assert await check(session, monitor, respond(200, text=changed)) == "baseline"
    again = PAGE.replace("100", "300")
    assert await check(session, monitor, respond(200, text=again)) == "failed"
    assert (await stored(maker, monitor.id)).last_error == "invalid_pattern"


async def test_every_code_is_reachable():
    covered = {code for _, code in FETCH_FAILURES} | {
        "blocked_url",
        "dns_failed",
        "invalid_selector",
        "invalid_pattern",
    }
    assert covered == set(CheckErrorCode)


async def test_success_clears_last_error(maker, session, monitor):
    await check(session, monitor, respond(500))
    assert await check(session, monitor, respond(200, text=PAGE)) == "baseline"
    saved = await stored(maker, monitor.id)
    assert (saved.last_error, saved.consecutive_failures) == (None, 0)


async def test_unchanged_check_also_clears(maker, session, monitor):
    await check(session, monitor, respond(200, text=PAGE))
    await check(session, monitor, network_error)
    assert await check(session, monitor, respond(200, text=PAGE)) == "unchanged"
    assert (await stored(maker, monitor.id)).last_error is None


@pytest.mark.parametrize(
    "handler",
    [
        network_error,
        respond(500, text=f"error at {URL} {SELECTOR}"),
        respond(403, text=f"cannot open {URL} {SELECTOR}"),
        redirect_to("http://10.0.0.1/secret"),
        respond(200, text="<p>nothing</p>"),
    ],
)
async def test_last_error_holds_only_the_code(maker, session, monitor, handler):
    await check(session, monitor, handler)
    last_error = (await stored(maker, monitor.id)).last_error
    assert last_error in set(CheckErrorCode)
    for secret in ("8.8.8.8", "secret", "token", "10.0.0.1", SELECTOR, "cannot"):
        assert secret not in last_error


async def make_due(maker, monitor):
    async with maker() as s:
        past = datetime.now(UTC) - timedelta(minutes=1)
        await s.execute(
            update(Monitor).where(Monitor.id == monitor.id).values(next_check_at=past)
        )
        await s.commit()


async def test_worker_logs_failure_code(maker, monitor, caplog):
    await make_due(maker, monitor)
    async with client(respond(503)) as c:
        assert await process_one(maker, c) is True
    assert f"checked monitor {monitor.id}: failed (http_error)" in caplog.text
    assert "Traceback" not in caplog.text
    assert URL not in caplog.text


async def test_worker_logs_when_monitor_stops(maker, monitor, caplog, monkeypatch):
    monkeypatch.setattr(settings, "max_consecutive_failures", 1)
    await make_due(maker, monitor)
    async with client(network_error) as c:
        await process_one(maker, c)
    assert f"monitor {monitor.id} stopped after 1 consecutive failures" in caplog.text
    assert (await stored(maker, monitor.id)).status == "error"


async def test_unexpected_error_leaves_last_error(maker, monitor, caplog, monkeypatch):
    async with maker() as s:
        await s.execute(
            update(Monitor)
            .where(Monitor.id == monitor.id)
            .values(last_error="http_error", next_check_at=datetime.now(UTC))
        )
        await s.commit()

    def crash(request):
        raise RuntimeError("bug")

    async with client(crash) as c:
        await process_one(maker, c)
    assert f"unexpected error for monitor {monitor.id}: RuntimeError" in caplog.text
    assert "bug" not in caplog.text
    assert "Traceback" not in caplog.text
    assert (await stored(maker, monitor.id)).last_error == "http_error"


@pytest.mark.parametrize("code", ["selector_not_found", "access_denied"])
async def test_api_returns_last_error(client, engine, code):
    headers = await auth_headers(client)
    created = await client.post(
        "/api/v1/monitors", json={"name": "m", "url": URL}, headers=headers
    )
    monitor_id = created.json()["id"]
    assert created.json()["last_error"] is None

    maker = async_sessionmaker(engine)
    async with maker() as s:
        await s.execute(update(Monitor).values(last_error=code))
        await s.commit()

    resp = await client.get(f"/api/v1/monitors/{monitor_id}", headers=headers)
    assert resp.json()["last_error"] == code
    [listed] = (await client.get("/api/v1/monitors", headers=headers)).json()
    assert listed["last_error"] == code


@pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
def test_blank_selector_becomes_none(blank):
    assert MonitorCreate(name="m", url=URL, css_selector=blank).css_selector is None
    assert MonitorUpdate(css_selector=blank).css_selector is None


def test_real_selector_is_kept():
    assert MonitorCreate(name="m", url=URL, css_selector=" .a ").css_selector == " .a "


async def test_blank_selector_via_api(client):
    headers = await auth_headers(client)
    created = await client.post(
        "/api/v1/monitors",
        json={"name": "m", "url": URL, "css_selector": "   "},
        headers=headers,
    )
    assert created.json()["css_selector"] is None

    monitor_id = created.json()["id"]
    url = f"/api/v1/monitors/{monitor_id}"
    await client.patch(url, json={"css_selector": ".price"}, headers=headers)
    # An empty field clears the selector
    resp = await client.patch(url, json={"css_selector": ""}, headers=headers)
    assert resp.json()["css_selector"] is None


def collect_examples(node) -> list:
    if isinstance(node, dict):
        found = [v for k, v in node.items() if k in ("example", "examples")]
        return found + [x for v in node.values() for x in collect_examples(v)]
    if isinstance(node, list):
        return [x for v in node for x in collect_examples(v)]
    return []


@pytest.mark.parametrize(
    ("name", "model"),
    [("MonitorCreate", MonitorCreate), ("MonitorUpdate", MonitorUpdate)],
)
def test_openapi_examples_are_realistic(name, model):
    schema = app.openapi()["components"]["schemas"][name]
    [example] = schema["examples"]
    model.model_validate(example)  # the example is a valid request
    for found in collect_examples(schema):
        assert '"string"' not in json.dumps(found)
