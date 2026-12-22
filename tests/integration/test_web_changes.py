import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import settings
from app.models.change import Change
from app.models.monitor import Monitor
from app.models.snapshot import Snapshot
from app.models.user import User
from app.services.diff_service import compute_diff
from app.web.change_pages import MAX_DIFF_CHARS, MAX_DIFF_LINES
from tests.integration.test_web import signed_in
from tests.integration.test_web_monitors import (
    URL,
    assert_html,
    create,
    foreign_monitor_id,
)

NEWEST = datetime(2026, 3, 1, 12, 30, tzinfo=UTC)
PAGES = ["/monitors/{id}/changes", "/changes/{id}"]
SCRIPT = "<script>alert(1)</script>"
ESCAPED = "&lt;script&gt;alert(1)&lt;/script&gt;"


@pytest.fixture(autouse=True)
def web_settings(monkeypatch):
    """Independent of the developer's .env."""
    monkeypatch.setattr(settings, "cookie_secure", False)
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_monitor_create_attempts", 20)


@pytest.fixture
def db(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


async def add_changes(db, monitor_id, count=1, **values) -> list[uuid.UUID]:
    """Changes one minute apart, the newest first, with summaries "change-N"."""
    async with db() as s:
        old = Snapshot(monitor_id=monitor_id, content_hash="a" * 64, content_text="a")
        new = Snapshot(monitor_id=monitor_id, content_hash="b" * 64, content_text="b")
        s.add_all([old, new])
        await s.flush()
        changes = [
            Change(
                monitor_id=monitor_id,
                old_snapshot_id=old.id,
                new_snapshot_id=new.id,
                **{
                    "diff_text": compute_diff("old text", "new text"),
                    "ai_summary": f"change-{i}.",
                    "summary_status": "done",
                    "detected_at": NEWEST - timedelta(minutes=i),
                    **values,
                },
            )
            for i in range(count)
        ]
        s.add_all(changes)
        await s.commit()
        return [c.id for c in changes]


async def set_values(db, model, **values) -> None:
    async with db() as s:
        await s.execute(update(model).values(**values))
        await s.commit()


def shown(resp) -> list[int]:
    return [int(n) for n in re.findall(r"change-(\d+)\.", resp.text)]


# Access


async def test_owner_sees_history_and_change(client, db):
    await signed_in(client)
    monitor_id = await create(client, name="Price")
    [change_id] = await add_changes(db, monitor_id)

    page = await client.get(f"/monitors/{monitor_id}/changes")
    assert_html(page, 200)
    assert "Price" in page.text
    assert "change-0." in page.text
    link = f'<a class="time" href="/changes/{change_id}">2026-03-01 12:30 UTC</a>'
    assert link in page.text

    page = await client.get(f"/changes/{change_id}")
    assert_html(page, 200)
    assert "Price" in page.text
    assert "change-0." in page.text
    assert "2026-03-01 12:30 UTC" in page.text
    assert f'href="/monitors/{monitor_id}/changes"' in page.text
    assert page.headers["cache-control"] == "no-store"


async def test_foreign_history_and_change_are_html_404(client, db):
    await signed_in(client)
    foreign_id = await foreign_monitor_id(client)
    [change_id] = await add_changes(db, foreign_id)

    resp = await client.get(f"/monitors/{foreign_id}/changes")
    assert_html(resp, 404)
    assert "This monitor does not exist." in resp.text
    resp = await client.get(f"/changes/{change_id}")
    assert_html(resp, 404)
    assert "This change does not exist." in resp.text
    assert "change-0." not in resp.text


@pytest.mark.parametrize("bad_id", [str(uuid.UUID(int=1)), "not-a-uuid", "%00"])
@pytest.mark.parametrize("path", PAGES)
async def test_missing_or_malformed_id_is_html_404(client, path, bad_id):
    await signed_in(client)
    assert_html(await client.get(path.format(id=bad_id)), 404)


@pytest.mark.parametrize("path", PAGES)
async def test_requires_session(client, path):
    target = path.format(id=uuid.uuid4())
    resp = await client.get(target)
    assert resp.status_code == 303
    assert resp.headers["location"] == f"/login?next={target}"


async def test_login_redirect_keeps_page_number(client):
    path = f"/monitors/{uuid.uuid4()}/changes"
    resp = await client.get(f"{path}?page=2")
    assert resp.headers["location"] == f"/login?next={path}%3Fpage%3D2"


async def test_monitor_name_links_to_history(client):
    await signed_in(client)
    monitor_id = await create(client, name="Price")
    page = await client.get("/monitors")
    assert f'<a href="/monitors/{monitor_id}/changes">Price</a>' in page.text


# History


async def test_empty_history(client):
    await signed_in(client)
    monitor_id = await create(client)
    resp = await client.get(f"/monitors/{monitor_id}/changes?page=5")
    assert_html(resp, 200)
    assert "No changes have been found yet." in resp.text
    assert "?page=" not in resp.text


async def test_exactly_one_full_page_has_no_links(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    await add_changes(db, monitor_id, 20)
    resp = await client.get(f"/monitors/{monitor_id}/changes")
    assert shown(resp) == list(range(20))
    assert "?page=" not in resp.text


async def test_pagination(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    await add_changes(db, monitor_id, 41)
    path = f"/monitors/{monitor_id}/changes"

    first = await client.get(path)
    assert shown(first) == list(range(20))
    assert "Page 1 of 3" in first.text
    assert "Newer" not in first.text
    assert f'href="{path}?page=2"' in first.text

    middle = await client.get(f"{path}?page=2")
    assert shown(middle) == list(range(20, 40))
    assert f'href="{path}?page=1"' in middle.text
    assert f'href="{path}?page=3"' in middle.text

    last = await client.get(f"{path}?page=3")
    assert shown(last) == [40]
    assert f'href="{path}?page=2"' in last.text
    assert "Older" not in last.text


async def test_changes_with_equal_times_are_not_repeated(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    await add_changes(db, monitor_id, 25, detected_at=NEWEST)
    path = f"/monitors/{monitor_id}/changes"
    seen = shown(await client.get(path)) + shown(await client.get(f"{path}?page=2"))
    assert sorted(seen) == list(range(25))


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        ("0", 1),
        ("-1", 1),
        ("abc", 1),
        ("", 1),
        ("1.5", 1),
        ("3", 2),  # past the end: the last page
        ("9" * 30, 2),  # does not fit into a bigint
        ("9" * 5000, 1),  # more digits than int() accepts
    ],
)
async def test_invalid_page_number(client, db, page, expected):
    await signed_in(client)
    monitor_id = await create(client)
    await add_changes(db, monitor_id, 21)
    resp = await client.get(f"/monitors/{monitor_id}/changes", params={"page": page})
    assert_html(resp, 200)
    assert f"Page {expected} of 2" in resp.text


@pytest.mark.parametrize(
    ("status", "message"),
    [
        ("pending", "The summary is not ready yet"),
        ("failed", "The summary could not be created"),
    ],
)
async def test_missing_summary_is_explained(client, db, status, message):
    await signed_in(client)
    monitor_id = await create(client)
    [change_id] = await add_changes(
        db, monitor_id, ai_summary=None, summary_status=status
    )
    for path in (f"/monitors/{monitor_id}/changes", f"/changes/{change_id}"):
        assert message in (await client.get(path)).text


# Diff


def diff_line(kind: str, mark: str, text: str) -> str:
    tag = {"removed": "del", "added": "ins"}.get(kind, "span")
    return (
        f'<div class="diff-line diff-{kind}"><span class="diff-mark">{mark}</span>'
        f'<{tag} class="diff-text">{text}</{tag}></div>'
    )


async def test_diff_lines_have_classes_and_signs(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    diff = compute_diff("same\n  old", "same\n  new")
    [change_id] = await add_changes(db, monitor_id, diff_text=diff)
    text = (await client.get(f"/changes/{change_id}")).text
    context = text.index(diff_line("context", "", "same"))
    removed = text.index(diff_line("removed", "−", "  old"))
    added = text.index(diff_line("added", "+", "  new"))
    assert context < removed < added
    # Neither the file header nor the hunk header is part of the page's text
    assert "@@" not in text and "--- old" not in text
    assert "too large" not in text
    assert "lines removed: 1" in text and "lines added: 1" in text


async def test_diff_at_the_limit_is_shown_in_full(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    diff = "\n".join(f"+line-{i}." for i in range(MAX_DIFF_LINES))
    [change_id] = await add_changes(db, monitor_id, diff_text=diff)
    resp = await client.get(f"/changes/{change_id}")
    assert resp.text.count('class="diff-line') == MAX_DIFF_LINES
    assert "too large" not in resp.text


async def test_large_diff_is_truncated(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    diff = "\n".join(f"+line-{i}." for i in range(MAX_DIFF_LINES + 1))
    [change_id] = await add_changes(db, monitor_id, diff_text=diff)
    resp = await client.get(f"/changes/{change_id}")
    assert resp.text.count('class="diff-line') == MAX_DIFF_LINES
    assert f"line-{MAX_DIFF_LINES - 1}." in resp.text
    assert f"line-{MAX_DIFF_LINES}." not in resp.text
    assert "too large to show in full" in resp.text


def many_hunks(changed_lines: int) -> str:
    """A real diff: every changed line is far from the others."""
    old, new = [], []
    for i in range(changed_lines):
        old += [f"same-{i}-{n}" for n in range(5)]
        new += [f"same-{i}-{n}" for n in range(5)] + [f"new-{i}"]
    return compute_diff("\n".join(old), "\n".join(new))


async def test_truncated_diff_reports_the_number_of_visible_lines(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    [change_id] = await add_changes(db, monitor_id, diff_text=many_hunks(300))
    text = (await client.get(f"/changes/{change_id}")).text
    visible = text.count('class="diff-line')
    assert visible == MAX_DIFF_LINES
    assert f"(lines: {visible})" in text
    # The first hunk header is neither shown nor counted, the others are both
    assert text.index("diff-context") < text.index("diff-hunk")
    # Totals of a cut diff are unknown, so the legend does not claim any
    assert "lines added:" not in text


async def test_first_hunk_header_does_not_use_up_the_limit(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    lines = "\n".join(f"line-{i}." for i in range(MAX_DIFF_LINES))
    [change_id] = await add_changes(db, monitor_id, diff_text=compute_diff("", lines))
    text = (await client.get(f"/changes/{change_id}")).text
    assert text.count('class="diff-line') == MAX_DIFF_LINES
    assert "too large" not in text
    assert f"lines added: {MAX_DIFF_LINES}" in text


async def test_diff_with_one_huge_line_is_truncated(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    diff = "+" + "x" * (MAX_DIFF_CHARS * 2)
    [change_id] = await add_changes(db, monitor_id, diff_text=diff)
    resp = await client.get(f"/changes/{change_id}")
    assert len(resp.text) < MAX_DIFF_CHARS + 10_000
    assert "too large to show in full" in resp.text


# The monitor's header and side column


async def test_pages_show_the_monitor_itself(client, db):
    await signed_in(client)
    monitor_id = await create(client, css_selector="#a > b", interval_minutes="45")
    [change_id] = await add_changes(db, monitor_id)
    await set_values(db, Monitor, status="paused", last_checked_at=NEWEST)
    for path in (f"/monitors/{monitor_id}/changes", f"/changes/{change_id}"):
        text = (await client.get(path)).text
        assert "<strong>Example</strong>" in text
        assert "</svg>Paused</span>" in text
        assert "<code>#a &gt; b</code>" in text
        assert "<dd>45 min</dd>" in text
        assert "<dd>2026-03-01 12:30 UTC</dd>" in text

    await set_values(db, Monitor, css_selector=None, last_checked_at=None)
    text = (await client.get(f"/monitors/{monitor_id}/changes")).text
    assert "the whole page is watched" in text
    assert "<dd>Not checked yet</dd>" in text


# Untrusted content


async def test_everything_is_escaped(client, db):
    await signed_in(client)
    monitor_id = await create(client, name=SCRIPT)
    [change_id] = await add_changes(
        db,
        monitor_id,
        diff_text=compute_diff("a", SCRIPT),
        ai_summary=f"Summary {SCRIPT}",
    )
    await set_values(db, Monitor, url=f'http://8.8.8.8/"{SCRIPT}')

    history = await client.get(f"/monitors/{monitor_id}/changes")
    change = await client.get(f"/changes/{change_id}")
    for resp in (history, change):
        assert_html(resp, 200)
        assert "<script>" not in resp.text
        assert f"Summary {ESCAPED}" in resp.text
        assert f"<title>Change{'s' if resp is history else ''}: {ESCAPED}" in resp.text
        assert f'href="http://8.8.8.8/&#34;{ESCAPED}"' in resp.text
    assert diff_line("added", "+", ESCAPED) in change.text


async def test_page_url_is_a_safe_link(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    [change_id] = await add_changes(db, monitor_id)
    for path in (f"/monitors/{monitor_id}/changes", f"/changes/{change_id}"):
        text = (await client.get(path)).text
        assert f'<a href="{URL}" rel="noopener noreferrer">{URL}</a>' in text


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "JavaScript://8.8.8.8/%0aalert(1)",
        " javascript:alert(1)",
        "java\tscript:alert(1)",
        "data:text/html,x",
        "//8.8.8.8/",
        "http://[broken",
    ],
)
async def test_other_schemes_are_not_links(client, db, url):
    await signed_in(client)
    monitor_id = await create(client)
    [change_id] = await add_changes(db, monitor_id)
    # Such a URL cannot be saved through the forms: this is a second barrier
    await set_values(db, Monitor, url=url)
    for path in (f"/monitors/{monitor_id}/changes", f"/changes/{change_id}"):
        resp = await client.get(path)
        assert_html(resp, 200)
        assert f'<span class="muted">{url}</span>' in resp.text
        assert "noreferrer" not in resp.text


# Language


async def test_pages_in_ukrainian(client, db):
    await signed_in(client)
    monitor_id = await create(client)
    path = f"/monitors/{monitor_id}/changes"
    await set_values(db, User, language="uk")
    assert "Змін ще не виявлено." in (await client.get(path)).text

    diff = "+x\n" * (MAX_DIFF_LINES + 1)
    ids = await add_changes(db, monitor_id, 21, diff_text=diff)
    history = await client.get(path)
    assert "Сторінка 1 з 2" in history.text
    assert "Старіші" in history.text
    assert "Новіші" in (await client.get(f"{path}?page=2")).text

    change = await client.get(f"/changes/{ids[0]}")
    assert "Що змінилося" in change.text
    assert "Зміна завелика" in change.text
    # The summary stays in the language it was saved in
    assert "change-0." in change.text
