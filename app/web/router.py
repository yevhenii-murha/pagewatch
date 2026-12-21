from datetime import UTC

from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import rate_limit
from app.core.config import settings
from app.core.security import create_access_token
from app.db.session import get_session
from app.models.user import User
from app.schemas.user import UserCreate
from app.services.auth_service import (
    AuthService,
    EmailAlreadyRegisteredError,
    InvalidCredentialsError,
)
from app.services.check_errors import CheckErrorCode
from app.services.monitor_service import MonitorService
from app.web.csrf import CSRF_COOKIE, verify_csrf
from app.web.deps import (
    clear_session_cookie,
    get_optional_web_user,
    get_web_user,
    safe_next,
    set_session_cookie,
)
from app.web.templating import render

# Every unsafe request to these pages must carry the CSRF token. Router-level
# dependencies run before the route's own, so a forged request is rejected
# before it can count against a rate limit.
router = APIRouter(include_in_schema=False, dependencies=[Depends(verify_csrf)])

# bcrypt 5 refuses longer passwords with ValueError instead of failing the check
MAX_PASSWORD_BYTES = 72

KNOWN_CHECK_ERRORS = frozenset(CheckErrorCode)


def _redirect(location: str) -> RedirectResponse:
    return RedirectResponse(location, status_code=status.HTTP_303_SEE_OTHER)


@router.get("/")
async def index(user: User | None = Depends(get_optional_web_user)):
    return _redirect("/monitors" if user else "/login")


@router.get("/login")
async def login_form(request: Request, next: str | None = None):
    return render(request, "login.html", {"next": safe_next(next), "email": ""})


@router.post("/login", dependencies=[Depends(rate_limit("login", by="ip"))])
async def login(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    next: str = Form(""),
    session: AsyncSession = Depends(get_session),
):
    target = safe_next(next)
    try:
        if len(password.encode()) > MAX_PASSWORD_BYTES:
            raise InvalidCredentialsError
        access_token, _ = await AuthService(session).login(email, password)
    except InvalidCredentialsError:
        # One message for an unknown email and a wrong password alike
        return render(
            request,
            "login.html",
            {"next": target, "email": email, "error_key": "web_login_failed"},
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    response = _redirect(target)
    set_session_cookie(response, access_token)
    return response


@router.get("/register")
async def register_form(request: Request):
    return render(request, "register.html", {"email": "", "errors": []})


@router.post("/register", dependencies=[Depends(rate_limit("register", by="ip"))])
async def register(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    session: AsyncSession = Depends(get_session),
):
    try:
        # The same rules as the API's registration
        data = UserCreate(email=email, password=password)
    except ValidationError as e:
        fields = {error["loc"][0] for error in e.errors()}
        errors = [
            key
            for field, key in (
                ("email", "web_invalid_email"),
                ("password", "web_password_length"),
            )
            if field in fields
        ]
        return render(
            request,
            "register.html",
            {"email": email, "errors": errors},
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    try:
        user = await AuthService(session).register(data.email, data.password)
    except EmailAlreadyRegisteredError:
        return render(
            request,
            "register.html",
            {"email": email, "errors": ["web_email_taken"]},
            status_code=status.HTTP_409_CONFLICT,
        )
    response = _redirect("/monitors")
    set_session_cookie(response, create_access_token(user.id))
    return response


@router.post("/logout")
async def logout() -> Response:
    response = _redirect("/login")
    clear_session_cookie(response)
    # A fresh CSRF token for the next session
    response.delete_cookie(
        CSRF_COOKIE,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    return response


@router.get("/monitors")
async def monitors_page(
    request: Request,
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
):
    monitors = await MonitorService(session).list(user.id)
    rows = [
        {
            "name": m.name,
            "url": m.url,
            "status_key": f"web_status_{m.status}",
            "interval_minutes": m.interval_minutes,
            "last_checked_at": (
                m.last_checked_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
                if m.last_checked_at
                else None
            ),
            "error_key": (
                f"check_error_{m.last_error}"
                if m.last_error in KNOWN_CHECK_ERRORS
                else None
            ),
        }
        for m in monitors
    ]
    return render(request, "monitors.html", {"rows": rows}, user=user)
