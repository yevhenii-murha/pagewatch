from urllib.parse import quote

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.core.errors import ErrorCode
from app.web.templating import render


class WebRedirect(Exception):  # noqa: N818 - a control-flow signal, not an error
    """Raised by page dependencies to send the browser elsewhere with a 303."""

    def __init__(self, location: str, clear_session: bool = False):
        super().__init__(location)
        self.location = location
        self.clear_session = clear_session


def login_redirect(request: Request, clear_session: bool) -> WebRedirect:
    target = request.url.path
    if request.url.query:
        target += "?" + request.url.query
    return WebRedirect(f"/login?next={quote(target, safe='/')}", clear_session)


async def web_redirect_handler(request: Request, exc: WebRedirect) -> RedirectResponse:
    from app.web.deps import clear_session_cookie

    response = RedirectResponse(exc.location, status_code=303)
    if exc.clear_session:
        clear_session_cookie(response)
    return response


def is_api_request(request: Request) -> bool:
    return request.url.path.startswith("/api")


def error_page(
    request: Request,
    status_code: int,
    code: ErrorCode,
    headers: dict[str, str] | None = None,
) -> HTMLResponse:
    return render(
        request,
        "error.html",
        {"status_code": status_code, "message_key": f"error_{code}"},
        status_code=status_code,
        headers=headers,
    )
