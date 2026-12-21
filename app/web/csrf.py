import secrets

from fastapi import Request, status
from fastapi.responses import Response

from app.core.config import settings
from app.core.errors import AppError, ErrorCode

CSRF_COOKIE = "pw_csrf"
CSRF_FIELD = "csrf_token"
CSRF_HEADER = "X-CSRF-Token"  # for HTMX requests later
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def get_csrf_token(request: Request) -> str:
    """The visitor's token: from the cookie, or a new one for this request."""
    token = request.cookies.get(CSRF_COOKIE)
    if token:
        return token
    if not hasattr(request.state, "new_csrf_token"):
        request.state.new_csrf_token = secrets.token_urlsafe(32)
    return request.state.new_csrf_token


def ensure_csrf_cookie(request: Request, response: Response) -> None:
    """Issue the cookie on the first page a visitor sees."""
    new_token = getattr(request.state, "new_csrf_token", None)
    if new_token and not request.cookies.get(CSRF_COOKIE):
        response.set_cookie(
            CSRF_COOKIE,
            new_token,
            httponly=True,
            samesite="lax",
            secure=settings.cookie_secure,
            path="/",
        )


async def verify_csrf(request: Request) -> None:
    """Double-submit check for every unsafe request to the web pages.

    A page from another site can make the browser send our cookie, but it cannot
    read it, so it cannot put the same value into the form or a header.
    """
    if request.method in SAFE_METHODS:
        return
    cookie = request.cookies.get(CSRF_COOKIE)
    submitted = request.headers.get(CSRF_HEADER)
    if submitted is None:
        # Starlette caches the parsed form, so the route can still read it
        form = await request.form()
        value = form.get(CSRF_FIELD)
        submitted = value if isinstance(value, str) else None
    if not cookie or not submitted or not secrets.compare_digest(cookie, submitted):
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            ErrorCode.CSRF_FAILED,
            "CSRF token missing or invalid",
        )
