from enum import StrEnum

from fastapi import HTTPException
from pydantic import BaseModel


class ErrorCode(StrEnum):
    """Stable, machine-readable error codes in every 4xx API response.

    Clients branch on these instead of on the English "detail" text. Not to be
    confused with CheckErrorCode, which explains why a monitor check failed.
    """

    VALIDATION_ERROR = "validation_error"
    NOT_AUTHENTICATED = "not_authenticated"
    INVALID_TOKEN = "invalid_token"
    INVALID_CREDENTIALS = "invalid_credentials"
    EMAIL_TAKEN = "email_taken"
    NOT_FOUND = "not_found"
    METHOD_NOT_ALLOWED = "method_not_allowed"
    FORBIDDEN = "forbidden"
    MONITOR_NOT_FOUND = "monitor_not_found"
    CHANGE_NOT_FOUND = "change_not_found"
    MONITOR_LIMIT_REACHED = "monitor_limit_reached"
    RATE_LIMITED = "rate_limited"
    URL_NOT_ALLOWED = "url_not_allowed"
    INVALID_PATTERN = "invalid_pattern"
    CSRF_FAILED = "csrf_failed"
    HTTP_ERROR = "http_error"


# Used for an HTTPException raised without a code: by FastAPI itself (a missing
# bearer token), by Starlette routing (404, 405) or by future code
STATUS_CODES = {
    401: ErrorCode.NOT_AUTHENTICATED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
}


class AppError(HTTPException):
    def __init__(
        self,
        status_code: int,
        code: ErrorCode,
        detail: str,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(status_code, detail, headers)
        self.code = code


class ErrorResponse(BaseModel):
    """The body of every 4xx response. For 422, detail is FastAPI's error list."""

    detail: str | list
    code: ErrorCode
