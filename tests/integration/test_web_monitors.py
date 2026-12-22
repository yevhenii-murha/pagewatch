import hashlib
import json
import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import settings
from app.models.monitor import Monitor
from app.models.user import User
from app.services import monitor_service
from app.web import templating
from tests.integration.test_monitors import auth_headers, payload
from tests.integration.test_web import EMAIL, csrf, signed_in

URL = "http://8.8.8.8/page"
OTHER_URL = "http://8.8.4.4/other"
HTMX = {"HX-Request": "true", "HX-Current-URL": "http://test/monitors"}


@pytest.fixture(autouse=True)
def web_settings(monkeypatch):
    """Independent of the developer's .env."""
    monkeypatch.setattr(settings, "cookie_secure", False)
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_monitor_create_attempts", 20)


@pytest.fixture
def db(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


def form(**overrides) -> dict[str, str]:
    return {
        "name": "Example",
        "url": URL,
        "css_selector": "",
        "interval_minutes": "60",
        "ignore_patterns": "",
        **overrides,
    }


async def post(client, path, data=None, headers=None, with_csrf=True):
    data = dict(data or {})
    if with_csrf:
        data["csrf_token"] = await csrf(client)
    return await client.post(path, data=data, headers=headers)


async def create(client, **overrides) -> uuid.UUID:
    resp = await post(client, "/monitors/new", form(**overrides))
    assert resp.status_code == 303, resp.text
    return await only_monitor_id(client)


async def only_monitor_id(client) -> uuid.UUID:
    # The newest monitor of the signed-in user, through the API
    bearer = {"Authorization": f"Bearer {client.cookies['pw_session']}"}
    monitors = (await client.get("/api/v1/monitors", headers=bearer)).json()
    return uuid.UUID(monitors[0]["id"])


async def load(db, monitor_id) -> Monitor | None:
    async with db() as s:
        return await s.get(Monitor, monitor_id)


async def foreign_monitor_id(client) -> uuid.UUID:
    """A monitor of another user, created through the API."""
    headers = await auth_headers(client, "other@example.com")
    resp = await client.post("/api/v1/monitors", json=payload(), headers=headers)
    return uuid.UUID(resp.json()["id"])


def assert_html(resp, status_code):
    assert resp.status_code == status_code, resp.text
    assert resp.headers["content-type"].startswith("text/html")


# Every page and action, for the checks that apply to all of them
GET_PAGES = ["/monitors/new", "/monitors/{id}/edit", "/monitors/{id}/delete"]
POST_ACTIONS = [
    "/monitors/new",
    "/monitors/{id}/edit",
    "/monitors/{id}/pause",
    "/monitors/{id}/resume",
    "/monitors/{id}/delete",
]


# Common rules


@pytest.mark.parametrize("path", GET_PAGES + POST_ACTIONS)
async def test_requires_session(client, path):
    monitor_id = uuid.uuid4()
    target = path.format(id=monitor_id)
    if path in GET_PAGES:
        resp = await client.get(target)
        assert resp.status_code == 303
        assert resp.headers["location"] == f"/login?next={target}"
    if path in POST_ACTIONS:
        resp = await post(client, target, form())
        assert resp.status_code == 303
        assert resp.headers["location"].startswith("/login?next=")


@pytest.mark.parametrize("path", POST_ACTIONS)
async def test_post_without_csrf_is_rejected(client, db, path):
    await signed_in(client)
    monitor_id = await create(client)
    resp = await post(
        client, path.format(id=monitor_id), form(name="Changed"), with_csrf=False
    )
    assert_html(resp, 403)
    assert "Reload the page" in resp.text
    # Nothing changed: still one monitor, with the old name and status
    monitor = await load(db, monitor_id)
    assert (monitor.name, monitor.status) == ("Example", "active")
    async with db() as s:
        count = len((await s.execute(select(Monitor))).scalars().all())
    assert count == 1


@pytest.mark.parametrize("path", GET_PAGES[1:] + POST_ACTIONS[1:])
async def test_foreign_monitor_is_html_404(client, db, path):
    await signed_in(client)
    foreign_id = await foreign_monitor_id(client)
    target = path.format(id=foreign_id)
    if path in GET_PAGES:
        resp = await client.get(target)
    else:
        resp = await post(client, target, form(name="Hijacked"))
    assert_html(resp, 404)
    assert "This monitor does not exist." in resp.text
    monitor = await load(db, foreign_id)
    assert (monitor.name, monitor.status) == ("Test", "active")


@pytest.mark.parametrize("monitor_id", [None, "not-a-uuid"])
@pytest.mark.parametrize("path", GET_PAGES[1:] + POST_ACTIONS[1:])
async def test_missing_or_malformed_monitor_is_html_404(client, path, monitor_id):
    await signed_in(client)
    target = path.format(id=monitor_id or uuid.uuid4())
    if path in GET_PAGES:
        resp = await client.get(target)
    else:
        resp = await post(client, target, form())
    assert_html(resp, 404)


@pytest.mark.parametrize("path", ["/monitors/{id}/pause", "/monitors/{id}/resume"])
async def test_status_actions_are_post_only(client, path):
    await signed_in(client)
    monitor_id = await create(client)
    resp = await client.get(path.format(id=monitor_id))
    assert resp.status_code == 405


# Creating


async def test_new_form(client):
    await signed_in(client)
    resp = await client.get("/monitors/new")
    assert_html(resp, 200)
    assert 'action="/monitors/new"' in resp.text
    assert f'name="csrf_token" value="{client.cookies["pw_csrf"]}"' in resp.text
    assert 'name="interval_minutes" type="number" value="60"' in resp.text


async def test_create_monitor(client, db):
    await signed_in(client)
    resp = await post(
        client,
        "/monitors/new",
        form(
            name="Price",
            css_selector="#price",
            interval_minutes="30",
            # Windows line endings, blank and whitespace-only lines
            ignore_patterns="^Updated:\r\n\r\n   \r\n\\d{2}:\\d{2}\r\n",
        ),
    )
    assert resp.status_code == 303
    assert resp.headers["location"] == "/monitors"

    monitor = await load(db, await only_monitor_id(client))
    assert monitor.name == "Price"
    assert monitor.url == URL
    assert monitor.css_selector == "#price"
    assert monitor.interval_minutes == 30
    assert monitor.ignore_patterns == ["^Updated:", r"\d{2}:\d{2}"]

    page = await client.get("/monitors")
    assert "Price" in page.text


async def test_create_with_blank_selector_stores_none(client, db):
    await signed_in(client)
    monitor_id = await create(client, css_selector="   ")
    assert (await load(db, monitor_id)).css_selector is None


@pytest.mark.parametrize(
    ("overrides", "field", "message"),
    [
        ({"name": ""}, "name", "Enter a name of up to 255 characters."),
        ({"name": "x" * 256}, "name", "Enter a name of up to 255 characters."),
        ({"url": ""}, "url", "Enter a URL of up to 2048 characters."),
        ({"css_selector": "x" * 501}, "css_selector", "up to 500 characters"),
        ({"interval_minutes": ""}, "interval_minutes", "from 5 to 10080"),
        ({"interval_minutes": "abc"}, "interval_minutes", "from 5 to 10080"),
        ({"interval_minutes": "4"}, "interval_minutes", "from 5 to 10080"),
        ({"interval_minutes": "10081"}, "interval_minutes", "from 5 to 10080"),
        ({"interval_minutes": "7.5"}, "interval_minutes", "from 5 to 10080"),
        (
            {"ignore_patterns": "\n".join(f"p{i}" for i in range(21))},
            "ignore_patterns",
            "Up to 20 patterns",
        ),
        ({"ignore_patterns": "x" * 201}, "ignore_patterns", "Up to 20 patterns"),
    ],
)
async def test_create_validation_shows_form(client, db, overrides, field, message):
    await signed_in(client)
    resp = await post(client, "/monitors/new", form(**overrides))
    assert_html(resp, 422)
    assert message in resp.text
    assert f'id="{field}-error"' in resp.text
    assert "Please correct the highlighted fields." in resp.text
    async with db() as s:
        assert (await s.execute(select(Monitor))).first() is None


async def test_create_keeps_entered_values(client):
    await signed_in(client)
    resp = await post(
        client,
        "/monitors/new",
        form(
            name="My page",
            css_selector=".content",
            interval_minutes="3",
            ignore_patterns="^a\n^b",
        ),
    )
    assert_html(resp, 422)
    assert 'value="My page"' in resp.text
    assert f'value="{URL}"' in resp.text
    assert 'value=".content"' in resp.text
    assert 'type="number" value="3"' in resp.text
    assert ">^a\n^b</textarea>" in resp.text


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1/", "http://10.0.0.1/", "ftp://8.8.8.8/", "not a url"]
)
async def test_create_rejects_unsafe_url(client, url):
    await signed_in(client)
    resp = await post(client, "/monitors/new", form(url=url))
    assert_html(resp, 422)
    assert "This address is not allowed." in resp.text
    assert 'id="url-error"' in resp.text
    assert 'aria-invalid="true" aria-describedby="url-error"' in resp.text


async def test_create_rejects_invalid_pattern(client):
    await signed_in(client)
    resp = await post(client, "/monitors/new", form(ignore_patterns="ok\n("))
    assert_html(resp, 422)
    assert "An ignore pattern is invalid." in resp.text
    assert ">ok\n(</textarea>" in resp.text


async def test_create_over_monitor_limit(client, monkeypatch):
    monkeypatch.setattr(monitor_service, "MAX_MONITORS_PER_USER", 1)
    await signed_in(client)
    await create(client)
    resp = await post(client, "/monitors/new", form(name="Second"))
    assert_html(resp, 409)
    assert "You have reached the monitor limit." in resp.text
    assert 'value="Second"' in resp.text


async def test_form_escapes_entered_values(client):
    await signed_in(client)
    evil = '"><script>alert(1)</script>'
    resp = await post(
        client,
        "/monitors/new",
        form(
            name=evil,
            url='http://127.0.0.1/"><b>x',
            css_selector=evil,
            interval_minutes=evil,
            ignore_patterns="</textarea><script>alert(2)</script>",
        ),
    )
    assert_html(resp, 422)
    assert "<script>" not in resp.text
    assert "<b>x" not in resp.text
    assert "</textarea><script>" not in resp.text
    assert "&#34;&gt;&lt;script&gt;alert(1)&lt;/script&gt;" in resp.text
    assert "&lt;/textarea&gt;&lt;script&gt;alert(2)&lt;/script&gt;" in resp.text


async def test_form_page_in_ukrainian(client, db):
    await signed_in(client)
    async with db() as s:
        # A signed-in user's own setting, not Accept-Language
        await s.execute(update(User).values(language="uk"))
        await s.commit()
    resp = await post(client, "/monitors/new", form(interval_minutes="1"))
    assert_html(resp, 422)
    assert "Новий монітор" in resp.text
    assert "Введіть ціле число хвилин від 5 до 10080." in resp.text


# Rate limit


async def test_create_rate_limit_is_html(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_monitor_create_attempts", 2)
    await signed_in(client)
    for i in range(2):
        await post(client, "/monitors/new", form(name=f"m{i}"))
    resp = await post(client, "/monitors/new", form(name="third"))
    assert_html(resp, 429)
    assert int(resp.headers["Retry-After"]) >= 1
    assert "Too many attempts" in resp.text


@pytest.mark.parametrize("first", ["web", "api"])
async def test_web_and_api_share_the_monitor_limit(client, monkeypatch, first):
    monkeypatch.setattr(settings, "rate_limit_monitor_create_attempts", 2)
    await signed_in(client)
    bearer = {"Authorization": f"Bearer {client.cookies['pw_session']}"}

    async def via_web():
        return await post(client, "/monitors/new", form())

    async def via_api():
        return await client.post("/api/v1/monitors", json=payload(), headers=bearer)

    order = [via_web, via_api] if first == "web" else [via_api, via_web]
    for attempt in order:
        assert (await attempt()).status_code in (201, 303)
    assert (await via_web()).status_code == 429
    assert (await via_api()).status_code == 429


async def test_rate_limit_counts_per_user(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_monitor_create_attempts", 1)
    other = await auth_headers(client, "other@example.com")
    await client.post("/api/v1/monitors", json=payload(), headers=other)
    await signed_in(client)
    assert (await post(client, "/monitors/new", form())).status_code == 303


async def test_csrf_failure_does_not_use_up_monitor_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_monitor_create_attempts", 1)
    await signed_in(client)
    await post(client, "/monitors/new", form(), with_csrf=False)
    assert (await post(client, "/monitors/new", form())).status_code == 303


async def test_form_pages_are_not_rate_limited(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_monitor_create_attempts", 1)
    await signed_in(client)
    for _ in range(3):
        assert (await client.get("/monitors/new")).status_code == 200
    assert (await post(client, "/monitors/new", form())).status_code == 303


# Editing


async def test_edit_form_is_prefilled(client):
    await signed_in(client)
    monitor_id = await create(
        client,
        name="Prefilled",
        css_selector="h1",
        interval_minutes="15",
        ignore_patterns="^a\n^b",
    )
    resp = await client.get(f"/monitors/{monitor_id}/edit")
    assert_html(resp, 200)
    assert f'action="/monitors/{monitor_id}/edit"' in resp.text
    assert 'value="Prefilled"' in resp.text
    assert 'value="h1"' in resp.text
    assert 'type="number" value="15"' in resp.text
    assert ">^a\n^b</textarea>" in resp.text


async def test_edit_monitor(client, db):
    await signed_in(client)
    monitor_id = await create(client, css_selector="h1", ignore_patterns="^a")
    resp = await post(
        client,
        f"/monitors/{monitor_id}/edit",
        form(name="Edited", url=OTHER_URL, interval_minutes="120"),
    )
    assert resp.status_code == 303
    assert resp.headers["location"] == "/monitors"
    monitor = await load(db, monitor_id)
    assert monitor.name == "Edited"
    assert monitor.url == OTHER_URL
    assert monitor.interval_minutes == 120
    # Emptied fields are saved as empty
    assert monitor.css_selector is None
    assert monitor.ignore_patterns == []


@pytest.mark.parametrize(
    ("overrides", "status_code", "message"),
    [
        ({"name": ""}, 422, "Enter a name of up to 255 characters."),
        ({"interval_minutes": ""}, 422, "from 5 to 10080"),
        ({"url": "http://192.168.0.1/"}, 422, "This address is not allowed."),
        ({"ignore_patterns": "["}, 422, "An ignore pattern is invalid."),
    ],
)
async def test_edit_errors_keep_values(client, db, overrides, status_code, message):
    await signed_in(client)
    monitor_id = await create(client)
    data = form(**{"name": "Kept name", **overrides})
    resp = await post(client, f"/monitors/{monitor_id}/edit", data)
    assert_html(resp, status_code)
    assert message in resp.text
    assert "Edit monitor" in resp.text
    # The header names the monitor as it is saved, not as it was typed
    assert "<strong>Example</strong>" in resp.text
    if "name" not in overrides:
        assert 'value="Kept name"' in resp.text
    assert (await load(db, monitor_id)).name == "Example"


async def test_edit_does_not_count_against_create_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_monitor_create_attempts", 1)
    await signed_in(client)
    monitor_id = await create(client)
    for i in range(3):
        resp = await post(client, f"/monitors/{monitor_id}/edit", form(name=f"n{i}"))
        assert resp.status_code == 303


async def test_edit_of_url_resets_failures(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    async with db() as s:
        await s.execute(
            update(Monitor).values(consecutive_failures=2, last_error="dns_failed")
        )
        await s.commit()
    await post(client, f"/monitors/{monitor_id}/edit", form(url=OTHER_URL))
    monitor = await load(db, monitor_id)
    assert (monitor.consecutive_failures, monitor.last_error) == (0, None)


# Pause and resume


async def test_pause_and_resume_without_htmx(client, db):
    await signed_in(client)
    monitor_id = await create(client)

    resp = await post(client, f"/monitors/{monitor_id}/pause")
    assert resp.status_code == 303
    assert resp.headers["location"] == "/monitors"
    assert (await load(db, monitor_id)).status == "paused"

    resp = await post(client, f"/monitors/{monitor_id}/resume")
    assert resp.status_code == 303
    assert (await load(db, monitor_id)).status == "active"


async def test_pause_with_htmx_returns_only_the_row(client, db):
    await signed_in(client)
    monitor_id = await create(client, name="<b>Row</b>")

    resp = await post(client, f"/monitors/{monitor_id}/pause", headers=HTMX)
    assert_html(resp, 200)
    assert resp.text.lstrip().startswith(f'<li id="monitor-{monitor_id}"')
    assert resp.text.rstrip().endswith("</li>")
    assert resp.text.count("<li") == 1
    assert "<html" not in resp.text
    assert "Paused" in resp.text
    # The row now offers the opposite action, with a valid CSRF token
    assert f'hx-post="/monitors/{monitor_id}/resume"' in resp.text
    assert f'value="{client.cookies["pw_csrf"]}"' in resp.text
    assert "&lt;b&gt;Row&lt;/b&gt;" in resp.text
    assert "HX-Request" in resp.headers["vary"]
    assert resp.headers["cache-control"] == "no-store"
    assert (await load(db, monitor_id)).status == "paused"

    resp = await post(client, f"/monitors/{monitor_id}/resume", headers=HTMX)
    assert_html(resp, 200)
    assert f'hx-post="/monitors/{monitor_id}/pause"' in resp.text
    assert "Active" in resp.text


async def test_list_rows_use_htmx_forms_that_work_without_js(client):
    await signed_in(client)
    monitor_id = await create(client)
    page = await client.get("/monitors")
    assert f'action="/monitors/{monitor_id}/pause"' in page.text
    assert f'hx-post="/monitors/{monitor_id}/pause"' in page.text
    assert 'hx-target="closest li"' in page.text
    assert f'href="/monitors/{monitor_id}/edit"' in page.text
    assert f'href="/monitors/{monitor_id}/delete"' in page.text
    assert 'href="/monitors/new"' in page.text


async def test_resume_after_errors_resets_failures(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    async with db() as s:
        await s.execute(
            update(Monitor).values(
                status="error", consecutive_failures=5, last_error="http_error"
            )
        )
        await s.commit()
    page = await client.get("/monitors")
    assert f'hx-post="/monitors/{monitor_id}/resume"' in page.text

    resp = await post(client, f"/monitors/{monitor_id}/resume", headers=HTMX)
    assert resp.status_code == 200
    assert "The site answered with an error" not in resp.text
    monitor = await load(db, monitor_id)
    assert monitor.status == "active"
    assert (monitor.consecutive_failures, monitor.last_error) == (0, None)


async def test_pause_keeps_failures(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    async with db() as s:
        await s.execute(update(Monitor).values(consecutive_failures=1))
        await s.commit()
    await post(client, f"/monitors/{monitor_id}/pause")
    assert (await load(db, monitor_id)).consecutive_failures == 1


async def test_failed_check_is_explained_in_the_list(client, db):
    await signed_in(client)
    await create(client)
    for status, prefix in (("active", "The last check failed. "), ("error", "")):
        values = {"status": status, "last_error": "too_large"}
        async with db() as s:
            await s.execute(update(Monitor).values(**values))
            await s.commit()
        page = await client.get("/monitors")
        assert f"<span>{prefix}The page is too large</span>" in page.text
        assert f'class="label label-{status}"' in page.text


@pytest.mark.parametrize(
    ("language", "message"),
    [
        ("en", "The site does not allow automated checks"),
        ("uk", "Сайт не дозволяє автоматичні перевірки"),
    ],
)
async def test_denied_access_is_explained(client, db, language, message):
    await signed_in(client)
    await create(client)
    async with db() as s:
        await s.execute(update(User).values(language=language))
        await s.execute(
            update(Monitor).values(status="error", last_error="access_denied")
        )
        await s.commit()
    page = await client.get("/monitors")
    assert f"<span>{message}</span>" in page.text


# Order of the list


# (name, status, last_error) from the oldest to the newest: the groups are mixed,
# with two monitors in each
MIXED_MONITORS = [
    ("error-old", "error", "http_error"),
    ("active-old", "active", None),
    ("paused-old", "paused", None),
    ("failing-old", "active", "timeout"),
    ("paused-failed-new", "paused", "timeout"),
    ("failing-new", "active", "dns_failed"),
    ("error-new", "error", "too_large"),
    ("active-new", "active", None),
]


async def add_monitors(db, email, monitors) -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    async with db() as s:
        user_id = await s.scalar(select(User.id).where(User.email == email))
        for i, (name, status, last_error) in enumerate(monitors):
            s.add(
                Monitor(
                    user_id=user_id,
                    name=name,
                    url=URL,
                    status=status,
                    last_error=last_error,
                    created_at=start + timedelta(hours=i),
                )
            )
        await s.commit()


async def listed_names(client) -> list[str]:
    page = await client.get("/monitors")
    assert_html(page, 200)
    return re.findall(r'<h2><a href="/monitors/[^"]+/changes">([^<]+)</a>', page.text)


async def test_list_shows_problem_monitors_first(client, db):
    await signed_in(client)
    await add_monitors(db, EMAIL, MIXED_MONITORS)
    # Within each group the newest is first, as before
    assert await listed_names(client) == [
        "error-new",
        "error-old",
        "failing-new",
        "failing-old",
        "active-new",
        "active-old",
        "paused-failed-new",
        "paused-old",
    ]


async def test_sorted_list_has_only_own_monitors(client, db):
    await auth_headers(client, "other@example.com")
    await add_monitors(db, "other@example.com", [("foreign", "error", "timeout")])
    await signed_in(client)
    await add_monitors(db, EMAIL, [("mine", "active", None)])
    assert await listed_names(client) == ["mine"]


async def test_api_list_keeps_newest_first(client, db):
    await signed_in(client)
    await add_monitors(db, EMAIL, MIXED_MONITORS)
    bearer = {"Authorization": f"Bearer {client.cookies['pw_session']}"}
    resp = await client.get("/api/v1/monitors", headers=bearer)
    assert resp.status_code == 200
    names = [monitor["name"] for monitor in resp.json()]
    assert names == [name for name, _, _ in reversed(MIXED_MONITORS)]


# HTMX errors


async def test_htmx_without_session_asks_for_full_redirect(client):
    resp = await post(client, f"/monitors/{uuid.uuid4()}/pause", headers=HTMX)
    # Not a 303: XMLHttpRequest would follow it and swap the login page in
    assert resp.status_code == 401
    assert resp.headers["HX-Redirect"] == "/login?next=/monitors"
    assert "location" not in resp.headers
    assert resp.text == ""


async def test_htmx_with_expired_session_clears_cookie(client):
    await csrf(client)
    client.cookies.set("pw_session", "expired-or-forged")
    resp = await post(client, f"/monitors/{uuid.uuid4()}/resume", headers=HTMX)
    assert resp.status_code == 401
    assert resp.headers["HX-Redirect"] == "/login?next=/monitors"
    assert "max-age=0" in resp.headers["set-cookie"].lower()


async def test_htmx_redirect_cannot_point_elsewhere(client):
    headers = {**HTMX, "HX-Current-URL": "https://evil.com//evil.com/x"}
    resp = await post(client, f"/monitors/{uuid.uuid4()}/pause", headers=headers)
    # Only the path is kept, and /login itself rejects "//" paths (safe_next)
    assert resp.headers["HX-Redirect"] == "/login?next=//evil.com/x"
    page = await client.get(resp.headers["HX-Redirect"])
    assert 'name="next" value="/monitors"' in page.text


async def test_htmx_csrf_failure_refreshes_page(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    resp = await post(
        client, f"/monitors/{monitor_id}/pause", headers=HTMX, with_csrf=False
    )
    assert resp.status_code == 403
    assert resp.headers["HX-Refresh"] == "true"
    assert resp.text == ""
    assert (await load(db, monitor_id)).status == "active"


async def test_htmx_foreign_monitor_refreshes_page(client, db):
    await signed_in(client)
    foreign_id = await foreign_monitor_id(client)
    resp = await post(client, f"/monitors/{foreign_id}/pause", headers=HTMX)
    assert resp.status_code == 404
    assert resp.headers["HX-Refresh"] == "true"
    assert (await load(db, foreign_id)).status == "active"


async def test_htmx_header_does_not_change_api_errors(client):
    resp = await client.get("/api/v1/monitors", headers=HTMX)
    assert resp.status_code == 401
    assert "HX-Refresh" not in resp.headers
    assert resp.json()["code"] == "not_authenticated"


# Deleting


async def test_delete_confirmation_page(client, db):
    await signed_in(client)
    monitor_id = await create(client, name="<i>Doomed</i>")
    resp = await client.get(f"/monitors/{monitor_id}/delete")
    assert_html(resp, 200)
    assert f'action="/monitors/{monitor_id}/delete"' in resp.text
    assert "&lt;i&gt;Doomed&lt;/i&gt;" in resp.text
    assert "Its history of changes is deleted too." in resp.text
    # Looking at the page deletes nothing
    assert await load(db, monitor_id) is not None


async def test_delete_monitor(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    resp = await post(client, f"/monitors/{monitor_id}/delete")
    assert resp.status_code == 303
    assert resp.headers["location"] == "/monitors"
    assert await load(db, monitor_id) is None
    page = await client.get("/monitors")
    assert "You have no monitors yet." in page.text


# Page setup


async def test_base_page_loads_local_htmx_with_safe_config(client):
    resp = await client.get("/login")
    assert re.search(
        r'<script src="/static/vendor/htmx\.min\.js\?v=\w+" defer></script>', resp.text
    )
    assert "unpkg" not in resp.text and "cdn" not in resp.text.lower()
    meta = re.search(r"<meta name=\"htmx-config\" content='([^']*)'>", resp.text)
    assert json.loads(meta.group(1)) == {
        "allowEval": False,
        "allowScriptTags": False,
        "includeIndicatorStyles": False,
        "selfRequestsOnly": True,
        "historyCacheSize": 0,
        # HTMX's defaults, plus 422 and 429: their messages must be shown
        "responseHandling": [
            {"code": "204", "swap": False},
            {"code": "[23]..|422|429", "swap": True},
            {"code": "[45]..", "swap": False, "error": True},
        ],
    }


async def test_static_addresses_have_the_version_of_the_content(client):
    page = (await client.get("/login")).text
    urls = re.findall(r'"(/static/[^"]*)"', page)
    assert [url.split("?")[0] for url in urls] == [
        "/static/app.css",
        "/static/vendor/htmx.min.js",
    ]
    for url in urls:
        resp = await client.get(url)
        assert resp.status_code == 200
        digest = hashlib.sha256(resp.content).hexdigest()
        assert url.split("?")[1] == f"v={digest[:12]}"


def test_static_version_follows_the_content(tmp_path, monkeypatch):
    monkeypatch.setattr(templating, "STATIC_DIR", tmp_path)
    file = tmp_path / "app.css"
    file.write_text("a {}")
    first = templating.static_url("app.css")
    assert templating.static_url("app.css") == first
    # Without restarting the app
    file.write_text("a { color: red }")
    assert templating.static_url("app.css") != first


async def test_htmx_is_served_locally_under_csp(client):
    resp = await client.get("/static/vendor/htmx.min.js")
    assert resp.status_code == 200
    assert "javascript" in resp.headers["content-type"]
    assert resp.headers["content-security-policy"] == (
        "default-src 'self'; base-uri 'none'; form-action 'self'; "
        "frame-ancestors 'none'"
    )
    page = await client.get("/login")
    csp = page.headers["content-security-policy"]
    assert "unsafe-inline" not in csp and "unsafe-eval" not in csp
