import logging
from collections.abc import Awaitable, Callable
from typing import Literal

from fastapi import Depends, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, settings
from app.core.errors import AppError, ErrorCode
from app.core.rate_limit import limiter
from app.db.session import get_session
from app.models.user import User
from app.services.auth_service import AuthService, InvalidTokenError

logger = logging.getLogger("pagewatch.rate_limit")

bearer_scheme = HTTPBearer()


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_session),
) -> User:
    try:
        return await AuthService(session).get_user_by_access_token(
            credentials.credentials
        )
    except InvalidTokenError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED,
            ErrorCode.INVALID_TOKEN,
            "Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None


def _check_limit(name: str, key: str) -> None:
    retry_after = limiter.hit(
        f"{name}:{key}",
        getattr(settings, f"rate_limit_{name}_attempts"),
        getattr(settings, f"rate_limit_{name}_window_seconds"),
    )
    if retry_after is not None:
        # Only the limit's name: no IP, email or user ID in the log
        logger.warning("rate limit exceeded: %s", name)
        raise AppError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            ErrorCode.RATE_LIMITED,
            "Too many requests",
            headers={"Retry-After": str(int(retry_after))},
        )


def rate_limit(name: str, by: Literal["ip", "user"]) -> Callable[..., Awaitable[None]]:
    """A dependency that allows rate_limit_<name>_attempts per window.

    by="ip" keys on the connecting address. X-Forwarded-For is deliberately
    ignored: any client can set it. by="user" runs after authentication, so an
    anonymous request gets 401, not 429.
    """
    # A typo in the name fails at import, not on the first request
    for field in (f"rate_limit_{name}_attempts", f"rate_limit_{name}_window_seconds"):
        if field not in Settings.model_fields:
            raise ValueError(f"Unknown rate limit setting: {field}")
    if by == "ip":

        async def by_ip(request: Request) -> None:
            if settings.rate_limit_enabled:
                host = request.client.host if request.client else "unknown"
                _check_limit(name, host)

        return by_ip

    async def by_user(user: User = Depends(get_current_user)) -> None:
        if settings.rate_limit_enabled:
            _check_limit(name, str(user.id))

    return by_user
