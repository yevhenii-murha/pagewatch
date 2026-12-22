from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.utils import is_body_allowed_for_status_code
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1 import auth, changes, monitors, telegram
from app.core.config import settings
from app.core.errors import STATUS_CODES, AppError, ErrorCode
from app.core.logging import setup_logging
from app.db.session import get_session
from app.web import router as web
from app.web.errors import (
    HTMX_REFRESH_STATUSES,
    WebRedirect,
    error_page,
    htmx_refresh,
    is_api_request,
    is_htmx,
    web_redirect_handler,
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # At startup rather than at import, so importing the app (as the tests do)
    # leaves the logging configuration alone
    setup_logging("api")
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> Response:
    # Starlette's class, not FastAPI's: routing raises it for 404 and 405
    if isinstance(exc, AppError):
        code = exc.code
    else:
        code = STATUS_CODES.get(exc.status_code, ErrorCode.HTTP_ERROR)
    if not is_body_allowed_for_status_code(exc.status_code):
        return Response(status_code=exc.status_code, headers=exc.headers)
    if (
        not is_api_request(request)
        and is_htmx(request)
        and exc.status_code in HTMX_REFRESH_STATUSES
    ):
        return htmx_refresh(exc.status_code)
    if not is_api_request(request):
        # A browser page: an HTML error page, keeping headers such as Retry-After
        return error_page(request, exc.status_code, code, exc.headers)
    return JSONResponse(
        {"detail": exc.detail, "code": code},
        status_code=exc.status_code,
        headers=exc.headers,
    )


VALIDATION_ERROR_KEYS = ("type", "loc", "msg")


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> Response:
    if not is_api_request(request):
        return error_page(request, 422, ErrorCode.VALIDATION_ERROR)
    # FastAPI's error list, minus "input" and "ctx": they echo what was sent
    # (a password, for one) or hold exception objects. Only known keys are kept,
    # so a field added by a future pydantic cannot leak either.
    detail = [
        {key: error[key] for key in VALIDATION_ERROR_KEYS if key in error}
        for error in exc.errors()
    ]
    return JSONResponse(
        {"detail": detail, "code": ErrorCode.VALIDATION_ERROR}, status_code=422
    )


app.add_exception_handler(WebRedirect, web_redirect_handler)

# Paths that keep their own headers: the API, and Swagger, which loads its
# scripts from a CDN that this CSP would block
NO_SECURITY_HEADERS = ("/api", "/docs", "/redoc", "/openapi.json", "/health")
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; base-uri 'none'; form-action 'self'; "
        "frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
}


@app.middleware("http")
async def web_security_headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    response = await call_next(request)
    if request.url.path.startswith(NO_SECURITY_HEADERS):
        return response
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if getattr(request.state, "web_user", None) is not None:
        # A page with personal data must not be kept by the browser or a proxy
        response.headers["Cache-Control"] = "no-store"
    return response


app.mount(
    "/static",
    StaticFiles(directory=Path(__file__).parent / "web" / "static"),
    name="static",
)
app.include_router(web.router)
app.include_router(auth.router, prefix="/api/v1")
app.include_router(monitors.router, prefix="/api/v1")
app.include_router(changes.router, prefix="/api/v1")
app.include_router(telegram.router, prefix="/api/v1")


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/health/db")
async def health_db(session: AsyncSession = Depends(get_session)):
    await session.execute(text("SELECT 1"))
    return {"db": "ok"}
