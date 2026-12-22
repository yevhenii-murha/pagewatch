from urllib.parse import quote, urlsplit

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.core.errors import ErrorCode
from app.web.templating import render


class WebRedirect(Exception):  # noqa: N818 - a control-flow signal, not an error
    """Raised by page dependencies to send the browser elsewhere with a 303."""

    def __init__(self, location: str, clear_session: bool = False):
        super().__init__(location)
        self.location = location
        self.clear_session = clear_session


def is_htmx(request: Request) -> bool:
    """A request made by HTMX, which swaps the answer into part of the page."""
    return request.headers.get("HX-Request") == "true"


def login_redirect(request: Request, clear_session: bool) -> WebRedirect:
    if is_htmx(request):
        # The page the user is on, not the POST endpoint HTMX called: after
        # signing in, the browser would GET that endpoint and find nothing.
        # The header comes from the client, but /login passes it through
        # safe_next, so it can never lead to another site.
        current = urlsplit(request.headers.get("HX-Current-URL", ""))
        target = current.path or "/"
        if current.query:
            target += "?" + current.query
    else:
        target = request.url.path
        if request.url.query:
            target += "?" + request.url.query
    return WebRedirect(f"/login?next={quote(target, safe='/')}", clear_session)


async def web_redirect_handler(request: Request, exc: WebRedirect) -> Response:
    from app.web.deps import clear_session_cookie

    if is_htmx(request):
        # XMLHttpRequest follows a 303 by itself, and HTMX would then put the
        # login page inside a table row. HX-Redirect makes it load the page
        # as a whole instead; HTMX reads it whatever the status.
        response: Response = Response(
            status_code=401, headers={"HX-Redirect": exc.location}
        )
    else:
        response = RedirectResponse(exc.location, status_code=303)
    if exc.clear_session:
        clear_session_cookie(response)
    return response


# Errors after which the page an HTMX request came from is out of date: a stale
# CSRF token, or a monitor deleted in another tab
HTMX_REFRESH_STATUSES = frozenset({403, 404})


def htmx_refresh(status_code: int) -> Response:
    """Tell HTMX to reload the whole page instead of swapping in an error."""
    return Response(status_code=status_code, headers={"HX-Refresh": "true"})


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
