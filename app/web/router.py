import uuid
from datetime import UTC, datetime
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import rate_limit
from app.core.config import settings
from app.core.errors import AppError, ErrorCode
from app.core.i18n import SUPPORTED_LANGUAGES
from app.core.security import create_access_token
from app.db.session import get_session
from app.models.monitor import Monitor
from app.models.user import User
from app.schemas.monitor import MonitorUpdate
from app.schemas.user import UserCreate, UserUpdate
from app.services.auth_service import (
    AuthService,
    EmailAlreadyRegisteredError,
    InvalidCredentialsError,
)
from app.services.change_service import (
    ChangeNotFoundError,
    ChangeService,
)
from app.services.change_service import (
    MonitorNotFoundError as ChangeMonitorNotFoundError,
)
from app.services.check_errors import CheckErrorCode
from app.services.monitor_service import (
    InvalidMonitorPatternError,
    InvalidMonitorURLError,
    MonitorLimitExceededError,
    MonitorNotFoundError,
    MonitorService,
)
from app.services.telegram_link_service import create_link_code, unlink
from app.web.change_pages import page_number, safe_link, visible_diff
from app.web.csrf import CSRF_COOKIE, verify_csrf
from app.web.deps import (
    clear_session_cookie,
    get_optional_web_user,
    get_web_user,
    safe_next,
    set_session_cookie,
    web_rate_limit,
)
from app.web.errors import is_htmx
from app.web.monitor_forms import MonitorForm, field_errors, monitor_form
from app.web.selector_check import SelectorCheck, check_selector, http_client
from app.web.templating import render

# Every unsafe request to these pages must carry the CSRF token. Router-level
# dependencies run before the route's own, so a forged request is rejected
# before it can count against a rate limit.
router = APIRouter(include_in_schema=False, dependencies=[Depends(verify_csrf)])

KNOWN_CHECK_ERRORS = frozenset(CheckErrorCode)
CHANGES_PER_PAGE = 20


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


def _utc(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _monitor_view(m: Monitor) -> dict[str, object]:
    """What the pages show about a monitor: its row, header and side column."""
    return {
        "id": m.id,
        "name": m.name,
        "url": m.url,
        "link": safe_link(m.url),
        "css_selector": m.css_selector,
        "status": m.status,
        "status_key": f"web_status_{m.status}",
        "interval_minutes": m.interval_minutes,
        "last_checked_at": _utc(m.last_checked_at) if m.last_checked_at else None,
        "error_key": (
            f"check_error_{m.last_error}"
            if m.last_error in KNOWN_CHECK_ERRORS
            else None
        ),
    }


def _monitor_not_found() -> AppError:
    # Also for another user's monitor and a malformed ID: nothing is revealed
    return AppError(
        status.HTTP_404_NOT_FOUND, ErrorCode.MONITOR_NOT_FOUND, "Monitor not found"
    )


async def _get_monitor(session: AsyncSession, user: User, monitor_id: str) -> Monitor:
    try:
        # A str path parameter rather than UUID: a malformed ID is a 404 page,
        # like any other missing monitor, not a 422
        return await MonitorService(session).get(user.id, uuid.UUID(monitor_id))
    except (ValueError, MonitorNotFoundError):
        raise _monitor_not_found() from None


def _form_page(
    request: Request,
    user: User,
    form: MonitorForm,
    *,
    monitor: Monitor | None = None,
    errors: dict[str, str] | None = None,
    check: SelectorCheck | None = None,
    status_code: int = status.HTTP_200_OK,
    headers: dict[str, str] | None = None,
) -> Response:
    """The form for a new monitor, or for the given one.

    The form holds what the user typed; the page around it shows the monitor
    as it is saved.
    """
    context: dict[str, object] = {
        "form": form,
        "errors": errors or {},
        "check": check,
    }
    if monitor is not None:
        context["monitor"] = _monitor_view(monitor)
    return render(
        request,
        "monitor_edit.html" if monitor is not None else "monitor_new.html",
        context,
        user=user,
        status_code=status_code,
        headers=headers,
    )


# The service's refusals: the field to show the message at ("form" for the
# whole form), the message key and the status code
SERVICE_ERRORS: dict[type[Exception], tuple[str, str, int]] = {
    InvalidMonitorURLError: (
        "url",
        "error_url_not_allowed",
        status.HTTP_422_UNPROCESSABLE_CONTENT,
    ),
    InvalidMonitorPatternError: (
        "ignore_patterns",
        "error_invalid_pattern",
        status.HTTP_422_UNPROCESSABLE_CONTENT,
    ),
    MonitorLimitExceededError: (
        "form",
        "error_monitor_limit_reached",
        status.HTTP_409_CONFLICT,
    ),
}
SERVICE_ERROR_TYPES = tuple(SERVICE_ERRORS)


def _attention_rank(monitor: Monitor) -> int:
    """The monitor's group in the list: the lower, the sooner it needs a look."""
    if monitor.status == "error":
        return 0
    if monitor.status == "paused":
        # Stopped on purpose, so an old failure does not matter
        return 3
    return 1 if monitor.last_error else 2


@router.get("/monitors")
async def monitors_page(
    request: Request,
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
):
    monitors = await MonitorService(session).list(user.id)
    # Only here, so the API keeps its order. The list is complete (no limit), and
    # sorted() is stable: within a group the newest monitors stay first.
    rows = [_monitor_view(m) for m in sorted(monitors, key=_attention_rank)]
    return render(request, "monitors.html", {"rows": rows}, user=user)


@router.get("/monitors/new")
async def new_monitor_form(request: Request, user: User = Depends(get_web_user)):
    return _form_page(request, user, MonitorForm())


@router.post(
    "/monitors/new",
    # The API's limit and counter: switching between the two gives no extra tries
    dependencies=[Depends(web_rate_limit("monitor_create"))],
)
async def create_monitor(
    request: Request,
    form: MonitorForm = Depends(monitor_form),
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        data = form.to_create()
    except ValidationError as e:
        return _form_page(
            request,
            user,
            form,
            errors=field_errors(e),
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    try:
        await MonitorService(session).create(user.id, data)
    except SERVICE_ERROR_TYPES as e:
        field, key, code = SERVICE_ERRORS[type(e)]
        return _form_page(request, user, form, errors={field: key}, status_code=code)
    return _redirect("/monitors")


async def _selector_check_page(
    request: Request,
    session: AsyncSession,
    user: User,
    form: MonitorForm,
    client: httpx.AsyncClient | None,
    monitor: Monitor | None = None,
) -> Response:
    # Gives the database connection back to the pool: a slow site must not hold
    # one. What was already loaded (user, monitor) stays readable.
    await session.close()
    check = await check_selector(form, user, client)
    headers = {**check.headers, "Vary": "HX-Request"}
    if is_htmx(request):
        # Only the result: the fields of the form are left alone
        return render(
            request,
            "_selector_check.html",
            {"check": check},
            user=user,
            status_code=check.status_code,
            headers=headers,
        )
    return _form_page(
        request,
        user,
        form,
        monitor=monitor,
        check=check,
        status_code=check.status_code,
        headers=headers,
    )


# The two GET routes are where the browser lands after signing in again, if the
# session had expired when the button was pressed without JavaScript


@router.get("/monitors/new/check-selector")
async def new_selector_check_opened_as_page():
    return _redirect("/monitors/new")


@router.get("/monitors/{monitor_id}/check-selector")
async def selector_check_opened_as_page(monitor_id: str):
    return _redirect(f"/monitors/{monitor_id}/edit")


@router.post("/monitors/new/check-selector")
async def check_new_monitor_selector(
    request: Request,
    form: MonitorForm = Depends(monitor_form),
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
    client: httpx.AsyncClient | None = Depends(http_client),
):
    return await _selector_check_page(request, session, user, form, client)


@router.post("/monitors/{monitor_id}/check-selector")
async def check_monitor_selector(
    request: Request,
    monitor_id: str,
    form: MonitorForm = Depends(monitor_form),
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
    client: httpx.AsyncClient | None = Depends(http_client),
):
    # The submitted values are checked, not the saved ones; the monitor is only
    # needed for the page around the form
    monitor = await _get_monitor(session, user, monitor_id)
    return await _selector_check_page(request, session, user, form, client, monitor)


@router.get("/monitors/{monitor_id}/edit")
async def edit_monitor_form(
    request: Request,
    monitor_id: str,
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
):
    monitor = await _get_monitor(session, user, monitor_id)
    form = MonitorForm.from_monitor(monitor)
    return _form_page(request, user, form, monitor=monitor)


@router.post("/monitors/{monitor_id}/edit")
async def edit_monitor(
    request: Request,
    monitor_id: str,
    form: MonitorForm = Depends(monitor_form),
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
):
    # Looked up first, so another user's monitor is a 404 even with bad input
    monitor = await _get_monitor(session, user, monitor_id)
    try:
        data = form.to_update()
    except ValidationError as e:
        return _form_page(
            request,
            user,
            form,
            monitor=monitor,
            errors=field_errors(e),
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    try:
        await MonitorService(session).update(user.id, monitor.id, data)
    except MonitorNotFoundError:
        raise _monitor_not_found() from None
    except SERVICE_ERROR_TYPES as e:
        field, key, code = SERVICE_ERRORS[type(e)]
        return _form_page(
            request,
            user,
            form,
            monitor=monitor,
            errors={field: key},
            status_code=code,
        )
    return _redirect("/monitors")


async def _set_status(
    request: Request,
    session: AsyncSession,
    user: User,
    monitor_id: str,
    new_status: Literal["active", "paused"],
) -> Response:
    monitor = await _get_monitor(session, user, monitor_id)
    try:
        monitor = await MonitorService(session).update(
            user.id, monitor.id, MonitorUpdate(status=new_status)
        )
    except MonitorNotFoundError:
        raise _monitor_not_found() from None
    if is_htmx(request):
        # Only the changed row: HTMX puts it in place of the old one
        return render(
            request,
            "_monitor_row.html",
            {"row": _monitor_view(monitor)},
            user=user,
            headers={"Vary": "HX-Request"},
        )
    response = _redirect("/monitors")
    response.headers["Vary"] = "HX-Request"
    return response


@router.post("/monitors/{monitor_id}/pause")
async def pause_monitor(
    request: Request,
    monitor_id: str,
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
):
    return await _set_status(request, session, user, monitor_id, "paused")


@router.post("/monitors/{monitor_id}/resume")
async def resume_monitor(
    request: Request,
    monitor_id: str,
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
):
    return await _set_status(request, session, user, monitor_id, "active")


@router.get("/monitors/{monitor_id}/delete")
async def delete_monitor_form(
    request: Request,
    monitor_id: str,
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
):
    monitor = await _get_monitor(session, user, monitor_id)
    return render(
        request, "monitor_delete.html", {"monitor": _monitor_view(monitor)}, user=user
    )


@router.post("/monitors/{monitor_id}/delete")
async def delete_monitor(
    monitor_id: str,
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
):
    monitor = await _get_monitor(session, user, monitor_id)
    try:
        await MonitorService(session).delete(user.id, monitor.id)
    except MonitorNotFoundError:
        raise _monitor_not_found() from None
    return _redirect("/monitors")


@router.get("/monitors/{monitor_id}/changes")
async def changes_page(
    request: Request,
    monitor_id: str,
    # A str: a page that is not a number shows the first page, not a 422
    page: str = "1",
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        history = await ChangeService(session).get_page(
            user.id, uuid.UUID(monitor_id), page_number(page), CHANGES_PER_PAGE
        )
    except (ValueError, ChangeMonitorNotFoundError):
        raise _monitor_not_found() from None
    return render(
        request,
        "changes.html",
        {
            "monitor": _monitor_view(history.monitor),
            "rows": [(c, _utc(c.detected_at)) for c in history.changes],
            "page": history.page,
            "pages": history.pages,
        },
        user=user,
    )


@router.get("/changes/{change_id}")
async def change_page(
    request: Request,
    change_id: str,
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        change = await ChangeService(session).get(user.id, uuid.UUID(change_id))
        monitor = await MonitorService(session).get(user.id, change.monitor_id)
    except (ValueError, ChangeNotFoundError, MonitorNotFoundError):
        raise AppError(
            status.HTTP_404_NOT_FOUND, ErrorCode.CHANGE_NOT_FOUND, "Change not found"
        ) from None
    lines, truncated = visible_diff(change.diff_text)
    return render(
        request,
        "change.html",
        {
            "monitor": _monitor_view(monitor),
            "change": change,
            "detected_at": _utc(change.detected_at),
            "lines": lines,
            "truncated": truncated,
        },
        user=user,
    )


def _settings_page(
    request: Request,
    user: User,
    *,
    code: str | None = None,
    language_error: bool = False,
    status_code: int = status.HTTP_200_OK,
) -> Response:
    return render(
        request,
        "settings.html",
        {
            "languages": sorted(SUPPORTED_LANGUAGES),
            "language_error": language_error,
            "code": code,
            # Rounded down, so the page never promises more time than there is
            "code_minutes": max(settings.telegram_link_code_ttl_seconds // 60, 1),
            "bot_username": settings.telegram_bot_username,
        },
        user=user,
        status_code=status_code,
    )


@router.get("/settings")
async def settings_page(request: Request, user: User = Depends(get_web_user)):
    return _settings_page(request, user)


@router.get("/settings/language")
@router.get("/settings/telegram/code")
async def settings_action_opened_as_page():
    # Where the browser lands after signing in again, if the session had expired
    # when one of the forms below was sent
    return _redirect("/settings")


@router.post("/settings/language")
async def change_language(
    request: Request,
    language: str = Form(""),
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        # The same rule as the API's PATCH /auth/me
        data = UserUpdate(language=language)
    except ValidationError:
        return _settings_page(
            request,
            user,
            language_error=True,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    await AuthService(session).update_language(user, data.language)
    return _redirect("/settings")


@router.post(
    "/settings/telegram/code",
    # The API's limit and counter, as for new monitors
    dependencies=[Depends(web_rate_limit("link_code"))],
)
async def issue_telegram_code(
    request: Request,
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
):
    # Shown in this response only. A redirect would have to carry the code in
    # a URL or a cookie, and only its hash is stored.
    code = await create_link_code(session, user.id)
    return _settings_page(request, user, code=code)


@router.get("/settings/telegram/unlink")
async def unlink_telegram_form(request: Request, user: User = Depends(get_web_user)):
    if not user.telegram_linked:
        return _redirect("/settings")
    return render(request, "telegram_unlink.html", user=user)


@router.post("/settings/telegram/unlink")
async def unlink_telegram(
    user: User = Depends(get_web_user),
    session: AsyncSession = Depends(get_session),
):
    await unlink(session, user.id)
    return _redirect("/settings")
