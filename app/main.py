from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.utils import is_body_allowed_for_status_code
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1 import auth, changes, monitors, telegram
from app.core.config import settings
from app.core.errors import STATUS_CODES, AppError, ErrorCode
from app.core.logging import setup_logging
from app.db.session import get_session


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
    return JSONResponse(
        {"detail": exc.detail, "code": code},
        status_code=exc.status_code,
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # The same detail list as FastAPI's default handler; jsonable_encoder copes
    # with values such as the exception objects in "ctx"
    return JSONResponse(
        jsonable_encoder({"detail": exc.errors(), "code": ErrorCode.VALIDATION_ERROR}),
        status_code=422,
    )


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
