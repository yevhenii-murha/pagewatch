from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from fastapi import Depends, Request
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import check_limit, require_limit_settings
from app.core.config import settings
from app.db.session import get_session
from app.models.user import User
from app.services.auth_service import AuthService, InvalidTokenError
from app.web.errors import login_redirect

SESSION_COOKIE = "pw_session"
DEFAULT_NEXT = "/monitors"


def set_session_cookie(response: Response, access_token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        access_token,
        # The session lives exactly as long as the access token inside it
        max_age=settings.access_token_expire_minutes * 60,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    # The same attributes as when it was set, or some browsers keep the cookie
    response.delete_cookie(
        SESSION_COOKIE,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def safe_next(value: str | None) -> str:
    """Only a path on this site: never another host, to prevent open redirects."""
    if not value or not value.startswith("/") or value.startswith(("//", "/\\")):
        return DEFAULT_NEXT
    # Browsers treat a backslash as a slash, and control characters are stripped
    if "\\" in value or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return DEFAULT_NEXT
    parts = urlsplit(value)
    if parts.scheme or parts.netloc:
        return DEFAULT_NEXT
    return value


async def _user_from_cookie(request: Request, session: AsyncSession) -> User | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    try:
        # The same check as the API's bearer tokens
        return await AuthService(session).get_user_by_access_token(token)
    except InvalidTokenError:
        return None


async def get_optional_web_user(
    request: Request, session: AsyncSession = Depends(get_session)
) -> User | None:
    user = await _user_from_cookie(request, session)
    if user is not None:
        request.state.web_user = user
    return user


async def get_web_user(
    request: Request, session: AsyncSession = Depends(get_session)
) -> User:
    """The signed-in user, or a redirect to the login page."""
    user = await _user_from_cookie(request, session)
    if user is None:
        had_cookie = SESSION_COOKIE in request.cookies
        raise login_redirect(request, clear_session=had_cookie)
    # Lets error pages and the security headers know a session is open
    request.state.web_user = user
    return user


def web_rate_limit(name: str) -> Callable[..., Awaitable[None]]:
    """The API's per-user limit for a page: the same name:user_id counter.

    It runs after get_web_user, so a visitor without a session is sent to the
    login page rather than counted.
    """
    require_limit_settings(name)

    async def by_web_user(user: User = Depends(get_web_user)) -> None:
        check_limit(name, str(user.id))

    return by_web_user
