import re

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import settings
from app.core.errors import ErrorCode
from app.core.i18n import MESSAGES
from app.models.user import User
from app.services.check_errors import CheckErrorCode
from tests.integration.test_auth import PASSWORD
from tests.integration.test_auth import login as api_login
from tests.integration.test_auth import register as api_register
from tests.integration.test_monitors import auth_headers, payload

EMAIL = "web@example.com"
SECURITY_HEADERS = (
    "content-security-policy",
    "x-content-type-options",
    "x-frame-options",
    "referrer-policy",
)


@pytest.fixture(autouse=True)
def web_settings(monkeypatch):
    """Independent of the developer's .env."""
    monkeypatch.setattr(settings, "cookie_secure", False)
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    for name, attempts in (("login", 10), ("register", 5)):
        monkeypatch.setattr(settings, f"rate_limit_{name}_attempts", attempts)


def set_cookie_headers(resp) -> dict[str, str]:
    """Set-Cookie headers by cookie name."""
    return {h.split("=", 1)[0]: h for h in resp.headers.get_list("set-cookie")}


async def csrf(client) -> str:
    """Visit a page so that the CSRF cookie is issued; return its value."""
    if "pw_csrf" not in client.cookies:
        await client.get("/login")
    return client.cookies["pw_csrf"]


async def web_register(client, email=EMAIL, password=PASSWORD):
    data = {"email": email, "password": password, "csrf_token": await csrf(client)}
    return await client.post("/register", data=data)


async def web_login(client, email=EMAIL, password=PASSWORD, **extra):
    data = {"email": email, "password": password, "csrf_token": await csrf(client)}
    return await client.post("/login", data={**data, **extra})


async def signed_in(client, email=EMAIL) -> None:
    resp = await web_register(client, email=email)
    assert resp.status_code == 303


# Sign-in


async def test_login_sets_session_and_csrf_cookies(client):
    first_visit = await client.get("/login")
    csrf_cookie = set_cookie_headers(first_visit)["pw_csrf"]
    await api_register(client, email=EMAIL)

    resp = await web_login(client)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/monitors"
    session_cookie = set_cookie_headers(resp)["pw_session"]

    for header in (csrf_cookie, session_cookie):
        lowered = header.lower()
        assert "httponly" in lowered
        assert "samesite=lax" in lowered
        assert "path=/" in lowered
        assert "secure" not in lowered.replace("samesite", "")
    max_age = settings.access_token_expire_minutes * 60
    assert f"max-age={max_age}" in session_cookie.lower()


async def test_cookies_are_secure_when_configured(client, monkeypatch):
    monkeypatch.setattr(settings, "cookie_secure", True)
    first_visit = await client.get("/login")
    assert "; secure" in set_cookie_headers(first_visit)["pw_csrf"].lower()

    await api_register(client, email=EMAIL)
    # httpx withholds Secure cookies over http, so pass the token explicitly
    token = client.cookies["pw_csrf"]
    resp = await client.post(
        "/login",
        data={"email": EMAIL, "password": PASSWORD, "csrf_token": token},
        headers={"Cookie": f"pw_csrf={token}"},
    )
    assert resp.status_code == 303
    assert "; secure" in set_cookie_headers(resp)["pw_session"].lower()


@pytest.mark.parametrize("email", [EMAIL, "nobody@example.com"])
async def test_wrong_credentials_show_one_message(client, email):
    await api_register(client, email=EMAIL)
    resp = await web_login(client, email=email, password="wrong-password")
    assert resp.status_code == 401
    assert resp.headers["content-type"].startswith("text/html")
    assert "Invalid email or password." in resp.text
    assert "pw_session" not in set_cookie_headers(resp)
    assert 'name="email"' in resp.text


async def test_wrong_credentials_pages_are_identical(client):
    await api_register(client, email=EMAIL)
    known = await web_login(client, password="wrong-password")
    unknown = await web_login(client, email="nobody@example.com", password="x" * 9)
    # Only the echoed email differs, never the message
    assert known.text.replace(EMAIL, "E") == unknown.text.replace(
        "nobody@example.com", "E"
    )


async def test_overlong_password_is_a_failed_login(client):
    await api_register(client, email=EMAIL)
    resp = await web_login(client, password="x" * 100)
    assert resp.status_code == 401


async def test_login_redirects_to_safe_next(client):
    await api_register(client, email=EMAIL)
    resp = await web_login(client, next="/monitors?page=2")
    assert resp.headers["location"] == "/monitors?page=2"


@pytest.mark.parametrize(
    "target",
    [
        "//evil.com",
        "https://evil.com",
        "/\\evil.com",
        "\\\\evil.com",
        "evil.com",
        "/\\/evil.com",
        "http:/evil.com",
        "/monitors\\..\\evil",
        "/\tevil",
        "",
    ],
)
async def test_open_redirect_is_ignored(client, target):
    await api_register(client, email=EMAIL)
    resp = await web_login(client, next=target)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/monitors"

    page = await client.get("/login", params={"next": target})
    assert 'name="next" value="/monitors"' in page.text


# Registration


async def test_register_signs_in(client):
    resp = await web_register(client)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/monitors"
    assert "pw_session" in set_cookie_headers(resp)
    page = await client.get("/monitors")
    assert page.status_code == 200
    assert EMAIL in page.text


async def test_register_with_taken_email(client):
    await api_register(client, email=EMAIL)
    resp = await web_register(client, email=EMAIL.upper())
    assert resp.status_code == 409
    assert "This email is already registered." in resp.text
    assert "pw_session" not in set_cookie_headers(resp)


@pytest.mark.parametrize(
    ("email", "password", "message"),
    [
        ("not-an-email", PASSWORD, "Enter a valid email address."),
        (EMAIL, "short", "The password must have at least 8 characters"),
        (EMAIL, "x" * 73, "no longer than 72 bytes"),
        (EMAIL, "п" * 40, "no longer than 72 bytes"),
    ],
)
async def test_register_validation_shows_form(client, email, password, message):
    resp = await web_register(client, email=email, password=password)
    assert resp.status_code == 422
    assert resp.headers["content-type"].startswith("text/html")
    assert message in resp.text


# CSRF


@pytest.mark.parametrize("path", ["/login", "/register", "/logout"])
async def test_post_without_csrf_token_is_rejected(client, path):
    await client.get("/login")  # the cookie exists, but the form lacks the field
    resp = await client.post(path, data={"email": EMAIL, "password": PASSWORD})
    assert resp.status_code == 403
    assert resp.headers["content-type"].startswith("text/html")
    assert "Reload the page" in resp.text


async def test_post_with_foreign_csrf_token_is_rejected(client):
    await client.get("/login")
    resp = await client.post(
        "/login",
        data={"email": EMAIL, "password": PASSWORD, "csrf_token": "attacker-token"},
    )
    assert resp.status_code == 403


async def test_post_without_csrf_cookie_is_rejected(client):
    resp = await client.post(
        "/login", data={"email": EMAIL, "password": PASSWORD, "csrf_token": "x" * 43}
    )
    assert resp.status_code == 403


async def test_csrf_header_is_accepted(client):
    await api_register(client, email=EMAIL)
    token = await csrf(client)
    resp = await client.post(
        "/login",
        data={"email": EMAIL, "password": PASSWORD},
        headers={"X-CSRF-Token": token},
    )
    assert resp.status_code == 303


async def test_csrf_failure_does_not_use_up_rate_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_login_attempts", 1)
    await api_register(client, email=EMAIL)
    await client.post("/login", data={"email": EMAIL, "password": PASSWORD})
    assert (await web_login(client)).status_code == 303


# Session


async def test_monitors_requires_session(client):
    resp = await client.get("/monitors")
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login?next=/monitors"


async def test_invalid_session_cookie_is_cleared(client):
    client.cookies.set("pw_session", "not-a-jwt")
    resp = await client.get("/monitors")
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login?next=/monitors"
    deleted = set_cookie_headers(resp)["pw_session"].lower()
    assert "max-age=0" in deleted
    assert "httponly" in deleted
    assert "samesite=lax" in deleted


async def test_index_redirects(client):
    resp = await client.get("/")
    assert (resp.status_code, resp.headers["location"]) == (303, "/login")
    await signed_in(client)
    resp = await client.get("/")
    assert (resp.status_code, resp.headers["location"]) == (303, "/monitors")


async def test_logout_requires_csrf_and_clears_cookies(client):
    await signed_in(client)
    assert (await client.post("/logout")).status_code == 403
    assert (await client.get("/monitors")).status_code == 200

    resp = await client.post("/logout", data={"csrf_token": client.cookies["pw_csrf"]})
    assert (resp.status_code, resp.headers["location"]) == (303, "/login")
    cleared = set_cookie_headers(resp)
    assert "max-age=0" in cleared["pw_session"].lower()
    assert "max-age=0" in cleared["pw_csrf"].lower()
    assert (await client.get("/monitors")).status_code == 303


# Monitors page


async def test_empty_monitor_list(client):
    await signed_in(client)
    resp = await client.get("/monitors")
    assert "You have no monitors yet." in resp.text


async def test_monitor_list_is_escaped_and_translated(client, engine):
    await signed_in(client)
    headers = await auth_headers(client, "api@example.com")  # another user
    await client.post(MONITORS_API, json=payload(name="Not mine"), headers=headers)

    token = client.cookies["pw_session"]
    bearer = {"Authorization": f"Bearer {token}"}
    name = "<script>alert(1)</script>"
    await client.post(MONITORS_API, json=payload(name=name), headers=bearer)
    async with async_sessionmaker(engine)() as s:
        await s.execute(update_monitors(last_error="selector_not_found"))
        await s.commit()

    resp = await client.get("/monitors")
    assert resp.status_code == 200
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in resp.text
    assert "<script>" not in resp.text
    assert "The CSS selector found nothing" in resp.text
    assert "Not mine" not in resp.text
    assert "Not checked yet" in resp.text
    # The JWT stays in the HttpOnly cookie, never in the page
    assert token not in resp.text


MONITORS_API = "/api/v1/monitors"


def update_monitors(**values):
    from app.models.monitor import Monitor

    return update(Monitor).values(**values)


# Rate limit


async def test_login_rate_limit_shows_html_page(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_login_attempts", 2)
    for _ in range(2):
        await web_login(client, password="wrong-password")
    resp = await web_login(client, password="wrong-password")
    assert resp.status_code == 429
    assert resp.headers["content-type"].startswith("text/html")
    assert int(resp.headers["Retry-After"]) >= 1
    assert "Too many attempts" in resp.text


async def test_web_and_api_share_the_login_limit(client, monkeypatch):
    # Alternating between the page and the API gives no extra attempts
    monkeypatch.setattr(settings, "rate_limit_login_attempts", 2)
    await web_login(client, password="wrong-password")
    await api_login(client, email=EMAIL, password="wrong-password")
    resp = await api_login(client, email=EMAIL, password="wrong-password")
    assert resp.status_code == 429
    assert resp.json()["code"] == "rate_limited"


async def test_web_login_without_rate_limit_keeps_api_login_working(
    client, monkeypatch
):
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    await api_register(client, email=EMAIL)
    for _ in range(15):
        assert (await web_login(client)).status_code == 303
    resp = await api_login(client, email=EMAIL)
    assert resp.status_code == 200
    assert resp.json()["token_type"] == "bearer"


# Language


@pytest.mark.parametrize(
    ("accept_language", "lang", "title"),
    [
        ("uk", "uk", "Вхід"),
        ("uk-UA,uk;q=0.9,en;q=0.8", "uk", "Вхід"),
        ("en-US,uk;q=0.5", "en", "Sign in"),
        ("de", "en", "Sign in"),
        ("", "en", "Sign in"),
    ],
)
async def test_language_from_accept_language(client, accept_language, lang, title):
    resp = await client.get("/login", headers={"Accept-Language": accept_language})
    assert f'<html lang="{lang}">' in resp.text
    assert f"<h1>{title}</h1>" in resp.text


async def test_language_from_user_setting(client, engine):
    await signed_in(client)
    async with async_sessionmaker(engine)() as s:
        await s.execute(update(User).values(language="uk"))
        await s.commit()
    resp = await client.get("/monitors", headers={"Accept-Language": "en"})
    assert '<html lang="uk">' in resp.text
    assert "У вас ще немає моніторів." in resp.text


def test_every_interface_key_is_translated():
    keys = [f"error_{code}" for code in ErrorCode]
    keys += [f"check_error_{code}" for code in CheckErrorCode]
    keys += [f"web_status_{s}" for s in ("active", "paused", "error")]
    for language, table in MESSAGES.items():
        missing = [k for k in keys if k not in table]
        assert not missing, (language, missing)
    assert set(MESSAGES["en"]) == set(MESSAGES["uk"])


# Errors and headers


async def test_unknown_page_is_html_404(client):
    resp = await client.get("/no-such-page", headers={"Accept-Language": "uk"})
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("text/html")
    assert "Такої сторінки не існує." in resp.text


async def test_api_errors_stay_json(client):
    resp = await client.get("/api/v1/no-such-endpoint")
    assert resp.status_code == 404
    assert resp.json() == {"detail": "Not Found", "code": "not_found"}
    resp = await client.get("/api/v1/auth/me")
    assert resp.json() == {"detail": "Not authenticated", "code": "not_authenticated"}


async def test_api_validation_error_stays_json(client):
    resp = await api_register(client, password="short")
    assert resp.status_code == 422
    assert resp.json()["code"] == "validation_error"


@pytest.mark.parametrize("path", ["/login", "/no-such-page", "/static/app.css"])
async def test_security_headers_on_pages(client, path):
    resp = await client.get(path)
    for header in SECURITY_HEADERS:
        assert header in resp.headers, header
    csp = resp.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert resp.headers["x-frame-options"] == "DENY"


@pytest.mark.parametrize(
    "path", ["/api/v1/auth/me", "/api/v1/nope", "/docs", "/openapi.json", "/health"]
)
async def test_no_security_headers_outside_pages(client, path):
    resp = await client.get(path)
    for header in SECURITY_HEADERS:
        assert header not in resp.headers, (path, header)


async def test_session_pages_are_not_cached(client):
    assert "cache-control" not in (await client.get("/login")).headers
    await signed_in(client)
    resp = await client.get("/monitors")
    assert resp.headers["cache-control"] == "no-store"


async def test_templates_have_no_inline_code():
    from app.web.templating import TEMPLATES_DIR

    for template in TEMPLATES_DIR.rglob("*.html"):
        source = template.read_text(encoding="utf-8")
        # Only external scripts from our own static_url(), with nothing inside
        scripts = re.findall(r"<script\b[^>]*>(.*?)</script>", source, re.S)
        assert source.count("<script") == len(scripts), template.name
        assert all(body == "" for body in scripts), template.name
        for tag in re.findall(r"<script\b[^>]*>", source):
            assert re.search(r'\ssrc="\{\{ static_url\(', tag), (template.name, tag)
        # HTMX attributes that run code: hx-on, hx-vals/hx-headers with js:
        assert "hx-on" not in source, template.name
        assert "js:" not in source, template.name
        assert "javascript:" not in source.lower(), template.name
        assert "style=" not in source, template.name
        assert "<style" not in source, template.name
        assert not re.search(r"\bon[a-z]+=", source), template.name
        assert "|safe" not in source.replace(" ", ""), template.name
