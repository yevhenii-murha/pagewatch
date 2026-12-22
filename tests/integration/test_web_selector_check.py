import io
import logging
import re
import uuid

import httpx
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import settings
from app.core.i18n import MESSAGES
from app.core.logging import setup_logging
from app.db.base import Base
from app.main import app
from app.models.monitor import Monitor
from app.models.user import User
from app.services.check_service import check_monitor
from app.web import selector_check
from app.web.selector_check import http_client
from tests.integration.test_web import signed_in
from tests.integration.test_web_monitors import (
    assert_html,
    create,
    foreign_monitor_id,
    form,
    load,
    post,
)

NEW = "/monitors/new/check-selector"
EDIT = "/monitors/{id}/check-selector"
HTMX = {"HX-Request": "true", "HX-Current-URL": "http://test/monitors/new"}
PAGE = """<html><body><h1>Shop</h1>
<p class="price">Price: 1200</p><p class="price">Price: 1300</p>
<script>var hidden = 1;</script></body></html>"""


@pytest.fixture(autouse=True)
def web_settings(monkeypatch):
    """Independent of the developer's .env."""
    monkeypatch.setattr(settings, "cookie_secure", False)
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_selector_check_attempts", 10)
    monkeypatch.setattr(settings, "rate_limit_selector_check_window_seconds", 600)


@pytest.fixture
def db(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def site(client):
    """The watched site: set .handler; .requests holds the URLs it was asked for."""

    class Site:
        requests: list[str] = []

        @staticmethod
        def handler(request):
            return httpx.Response(200, html=PAGE)

    fake = Site()
    fake.requests = []

    def handle(request):
        fake.requests.append(str(request.url))
        return fake.handler(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as outbound:
        # The client fixture clears the overrides
        app.dependency_overrides[http_client] = lambda: outbound
        yield fake


async def table_contents(db) -> dict[str, list]:
    async with db() as s:
        return {
            table.name: sorted(map(repr, (await s.execute(select(table))).all()))
            for table in Base.metadata.sorted_tables
        }


def excerpt(resp) -> str:
    return re.search(r'<pre class="excerpt"[^>]*>(.*?)</pre>', resp.text, re.S)[1]


# Results


async def test_htmx_gets_only_the_result(client, site):
    await signed_in(client)
    resp = await post(client, NEW, form(css_selector=".price"), headers=HTMX)
    assert_html(resp, 200)
    assert "<html" not in resp.text and "<form" not in resp.text
    assert "Elements found: 2" in resp.text
    assert excerpt(resp) == "Price: 1200\nPrice: 1300"
    assert resp.headers["vary"] == "HX-Request"
    assert resp.headers["cache-control"] == "no-store"


async def test_blank_selector_checks_the_whole_page(client, site):
    await signed_in(client)
    resp = await post(client, NEW, form(css_selector="  "), headers=HTMX)
    assert "the whole page is watched" in resp.text
    assert excerpt(resp) == "Shop\nPrice: 1200\nPrice: 1300"


async def test_text_is_the_one_a_real_check_saves(client, db, site):
    await signed_in(client)
    monitor_id = await create(client, css_selector=".price", ignore_patterns="1200")
    resp = await post(
        client,
        EDIT.format(id=monitor_id),
        form(css_selector=".price", ignore_patterns="1200"),
        headers=HTMX,
    )
    outbound = app.dependency_overrides[http_client]()
    async with db() as s:
        await check_monitor(s, await s.get(Monitor, monitor_id), outbound)
        snapshots = Base.metadata.tables["snapshots"]
        saved = (await s.execute(select(snapshots.c.content_text))).scalar_one()
    # The ignored line is shown too
    assert excerpt(resp) == saved == "Price: 1200\nPrice: 1300"


@pytest.mark.parametrize(("length", "truncated"), [(1000, False), (1001, True)])
async def test_long_text_is_cut(client, site, length, truncated):
    site.handler = lambda request: httpx.Response(200, html="x" * length)
    await signed_in(client)
    resp = await post(client, NEW, form(), headers=HTMX)
    assert excerpt(resp) == "x" * 1000
    assert ("characters: 1000 of 1001" in resp.text) is truncated


async def test_element_without_text_is_explained(client, site):
    site.handler = lambda request: httpx.Response(200, html="<div id=app></div>")
    await signed_in(client)
    resp = await post(client, NEW, form(css_selector="#app"), headers=HTMX)
    assert "Elements found: 1" in resp.text
    assert "There is no text here." in resp.text


async def test_result_is_escaped(client, site):
    evil = "&lt;/pre&gt;&lt;script&gt;alert(1)&lt;/script&gt;"
    site.handler = lambda request: httpx.Response(200, html=f"<p>{evil}</p>")
    await signed_in(client)
    for headers in (HTMX, None):
        resp = await post(client, NEW, form(), headers=headers)
        assert "<script>alert" not in resp.text
        assert excerpt(resp) == evil


# Failures


@pytest.mark.parametrize("headers", [HTMX, None])
@pytest.mark.parametrize(
    ("selector", "message"),
    [
        (".missing", "The CSS selector found nothing"),
        ("div[", "The CSS selector is invalid"),
    ],
)
async def test_selector_errors(client, site, headers, selector, message):
    await signed_in(client)
    resp = await post(client, NEW, form(css_selector=selector), headers=headers)
    assert_html(resp, 200)
    assert message in resp.text
    assert "excerpt" not in resp.text


async def test_too_much_text(client, site, monkeypatch):
    monkeypatch.setattr(settings, "extract_max_chars", 1000)
    site.handler = lambda request: httpx.Response(200, html="<div>" * 50 + "x" * 50)
    await signed_in(client)
    resp = await post(client, NEW, form(css_selector="div"), headers=HTMX)
    assert_html(resp, 200)
    assert "The page is too large" in resp.text
    assert "excerpt" not in resp.text


@pytest.mark.parametrize(
    ("status_code", "message"),
    [
        (500, "The site answered with an error"),
        (403, "The site does not allow automated checks"),
    ],
)
async def test_site_errors(client, site, status_code, message):
    site.handler = lambda request: httpx.Response(status_code, text="secret body")
    await signed_in(client)
    resp = await post(client, NEW, form(), headers=HTMX)
    assert_html(resp, 200)
    assert message in resp.text
    assert "secret body" not in resp.text


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (httpx.ConnectError("internal detail"), "The page could not be reached"),
        (httpx.ReadTimeout("internal detail"), "The page could not be reached"),
        (RuntimeError("internal detail"), "Something went wrong."),
    ],
)
async def test_exception_text_is_not_shown(client, site, caplog, error, message):
    def handler(request):
        raise error

    site.handler = handler
    await signed_in(client)
    resp = await post(client, NEW, form(), headers=HTMX)
    assert_html(resp, 200)
    assert message in resp.text
    assert "internal detail" not in resp.text + caplog.text


async def test_slow_site_is_given_up(client, site, monkeypatch):
    async def never(*args):
        await selector_check.asyncio.sleep(60)

    monkeypatch.setattr(selector_check, "load_page_text", never)
    monkeypatch.setattr(selector_check, "TOTAL_TIMEOUT_SECONDS", 0.01)
    await signed_in(client)
    resp = await post(client, NEW, form(), headers=HTMX)
    assert "The page could not be reached" in resp.text


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/secret",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "http://user:pass@8.8.8.8/",
        "http://8.8.8.8:99999/",
    ],
)
async def test_blocked_url_is_never_requested(client, site, url):
    await signed_in(client)
    resp = await post(client, NEW, form(url=url), headers=HTMX)
    assert_html(resp, 200)
    assert "The address is not allowed" in resp.text
    assert site.requests == []


async def test_redirect_to_blocked_url_is_not_followed(client, site):
    site.handler = lambda request: httpx.Response(
        302, headers={"location": "http://127.0.0.1/secret"}
    )
    await signed_in(client)
    resp = await post(client, NEW, form(), headers=HTMX)
    assert "The address is not allowed" in resp.text
    assert site.requests == [form()["url"]]


@pytest.mark.parametrize("headers", [HTMX, None])
@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"url": ""}, "Enter a URL"),
        ({"css_selector": "a" * 501}, "The CSS selector can be up to 500"),
    ],
)
async def test_invalid_input(client, site, monkeypatch, headers, overrides, message):
    monkeypatch.setattr(settings, "rate_limit_selector_check_attempts", 1)
    await signed_in(client)
    for _ in range(2):  # Does not use up the limit
        resp = await post(client, NEW, form(**overrides), headers=headers)
        assert_html(resp, 422)
        assert message in resp.text
    assert site.requests == []


# Access


@pytest.mark.parametrize("path", [NEW, EDIT])
async def test_requires_session(client, site, path):
    path = path.format(id=uuid.uuid4())
    resp = await post(client, path, form())
    assert (resp.status_code, resp.headers["location"]) == (303, f"/login?next={path}")
    resp = await post(client, path, form(), headers=HTMX)
    assert resp.status_code == 401
    assert resp.headers["HX-Redirect"] == "/login?next=/monitors/new"
    assert site.requests == []


@pytest.mark.parametrize("path", [NEW, EDIT])
async def test_requires_csrf(client, site, path):
    await signed_in(client)
    path = path.format(id=await create(client))
    resp = await post(client, path, form(), with_csrf=False)
    assert_html(resp, 403)
    assert site.requests == []


async def test_foreign_monitor_is_404(client, site):
    await signed_in(client)
    path = EDIT.format(id=await foreign_monitor_id(client))
    assert_html(await post(client, path, form()), 404)
    assert site.requests == []


async def test_url_opened_after_login_leads_to_the_form(client):
    await signed_in(client)
    for path in (NEW, EDIT.format(id=uuid.uuid4())):
        resp = await client.get(path)
        assert resp.status_code == 303
    assert resp.headers["location"] == path.replace("check-selector", "edit")
    resp = await client.get(NEW)
    assert resp.headers["location"] == "/monitors/new"


# Limit


async def test_limit_is_shared_by_both_forms_and_visible(client, site, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_selector_check_attempts", 2)
    await signed_in(client)
    edit = EDIT.format(id=await create(client))
    for path in (NEW, edit):
        assert (await post(client, path, form(), headers=HTMX)).status_code == 200

    resp = await post(client, NEW, form(), headers=HTMX)
    assert_html(resp, 429)
    assert int(resp.headers["Retry-After"]) >= 1
    assert "Too many attempts" in resp.text and "<html" not in resp.text

    # Without JavaScript the typed values are still in the form
    resp = await post(client, edit, form(name="Typed name"))
    assert_html(resp, 429)
    assert "Too many attempts" in resp.text and 'value="Typed name"' in resp.text
    assert len(site.requests) == 2

    # Per user, and apart from the limit for new monitors
    assert (await post(client, "/monitors/new", form())).status_code == 303
    client.cookies.clear()
    await signed_in(client, "second@example.com")
    assert (await post(client, NEW, form(), headers=HTMX)).status_code == 200


# Side effects


@pytest.mark.parametrize("selector", [".price", ".missing"])
async def test_nothing_is_written(client, db, site, selector):
    await signed_in(client)
    monitor_id = await create(client)
    async with db() as s:
        await s.execute(
            update(Monitor).values(consecutive_failures=3, last_error="http_error")
        )
        await s.commit()
    before = await table_contents(db)
    for path in (NEW, EDIT.format(id=monitor_id)):
        for headers in (HTMX, None):
            data = form(name="Other", css_selector=selector)
            await post(client, path, data, headers=headers)
    assert len(site.requests) == 4
    assert await table_contents(db) == before
    monitor = await load(db, monitor_id)
    assert (monitor.name, monitor.consecutive_failures) == ("Example", 3)


async def test_no_database_connection_is_held_during_the_fetch(client, engine, site):
    in_use = []

    def handler(request):
        in_use.append(engine.pool.checkedout())
        return httpx.Response(200, html=PAGE)

    site.handler = handler
    await signed_in(client)
    monitor_id = await create(client)
    for path in (NEW, EDIT.format(id=monitor_id)):
        assert (await post(client, path, form())).status_code == 200
    assert in_use == [0, 0]


async def test_logs_have_no_url_selector_or_text(client, site, monkeypatch):
    # The real configuration, at its most talkative
    monkeypatch.setattr(settings, "log_level", "DEBUG")
    loggers = [logging.getLogger(name) for name in ("", "httpx", "httpcore")]
    levels = [logger.level for logger in loggers]
    root = loggers[0]
    handlers = root.handlers[:]
    stream = io.StringIO()
    await signed_in(client)
    try:
        setup_logging("api")
        root.handlers[0].setStream(stream)
        data = form(url="http://8.8.8.8/private-path", css_selector=".price")
        await post(client, NEW, data, headers=HTMX)
        await post(client, NEW, {**data, "css_selector": ".absent"}, headers=HTMX)

        def broken(request):
            raise RuntimeError(f"cannot read {request.url}")

        site.handler = broken
        await post(client, NEW, data, headers=HTMX)
    finally:
        root.handlers[:] = handlers
        for logger, level in zip(loggers, levels, strict=True):
            logger.setLevel(level)
    output = stream.getvalue()
    assert "selector check failed: RuntimeError" in output
    for secret in ("private-path", "8.8.8.8", ".price", ".absent", "1200"):
        assert secret not in output


# The form


async def test_works_without_javascript(client, db, site):
    await signed_in(client)
    data = form(
        name="Typed", css_selector="h1", ignore_patterns="abc", url=form()["url"]
    )
    resp = await post(client, NEW, data)
    assert_html(resp, 200)
    assert "Elements found: 1" in resp.text
    assert 'action="/monitors/new"' in resp.text
    for value in ('value="Typed"', 'value="h1"', ">abc</textarea>"):
        assert value in resp.text
    async with db() as s:
        assert await s.scalar(select(func.count()).select_from(Monitor)) == 0


@pytest.mark.parametrize("path", ["/monitors/new", "/monitors/{id}/edit"])
async def test_button_in_both_forms(client, path):
    await signed_in(client)
    path = path.format(id=await create(client))
    page = (await client.get(path)).text
    target = path.removesuffix("/edit") + "/check-selector"
    [button] = re.findall(r'<button[^>]*id="check-selector"[^>]*>', page)
    assert f'formaction="{target}#selector-check"' in button
    assert f'hx-post="{target}"' in button
    assert 'hx-target="#selector-check"' in button
    assert 'hx-disabled-elt="this"' in button
    assert 'id="selector-check"' in page and 'id="check-progress"' in page
    assert 'class="btn small"' in button


@pytest.mark.parametrize("path", ["/monitors/new", "/monitors/{id}/edit"])
async def test_order_of_buttons_and_enter(client, path):
    await signed_in(client)
    path = path.format(id=await create(client))
    main = (await client.get(path)).text.split("<main>")[1]
    enter, check, save = re.findall(r"<button\b[^>]*>", main)
    # Enter in a field presses the first submit button of the form: it must go
    # to the form's own action, like the visible button at the end
    assert enter == '<button type="submit" class="enter-submit">'
    assert 'id="check-selector"' in check
    assert save == '<button type="submit" class="btn primary">'
    assert f'<form method="post" action="{path}"' in main

    # The check stands under the selector's hint, before the next field
    order = [
        'id="css_selector-hint"',
        'id="check-selector"',
        'id="check-selector-hint"',
        'id="check-progress"',
        'id="selector-check"',
        'id="interval_minutes"',
        'class="form-actions"',
    ]
    positions = [main.index(part) for part in order]
    assert positions == sorted(positions)


async def test_enter_button_is_out_of_reach_but_rendered(client):
    css = (await client.get("/static/app.css")).text
    rule = re.search(r"\.enter-submit \{([^}]*)\}", css)[1]
    # visibility: hidden takes it from the keyboard and screen readers
    assert "visibility: hidden" in rule and "position: absolute" in rule
    assert "display" not in rule


async def test_texts_in_ukrainian(client, db, site):
    await signed_in(client)
    async with db() as s:
        await s.execute(update(User).values(language="uk"))
        await s.commit()
    page = (await client.get("/monitors/new")).text
    assert "Перевірити селектор" in page
    assert MESSAGES["uk"]["web_check_hint"] in page
    resp = await post(client, NEW, form(css_selector=".price"), headers=HTMX)
    assert "Знайдено елементів: 2" in resp.text
    resp = await post(client, NEW, form(css_selector=".none"), headers=HTMX)
    assert "CSS-селектор нічого не знайшов" in resp.text
