import uuid

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, rate_limit
from app.core.errors import AppError, ErrorCode, ErrorResponse
from app.db.session import get_session
from app.models.user import User
from app.schemas.monitor import MonitorCreate, MonitorRead, MonitorUpdate
from app.services.monitor_service import (
    InvalidMonitorPatternError,
    InvalidMonitorURLError,
    MonitorLimitExceededError,
    MonitorNotFoundError,
    MonitorService,
)

router = APIRouter(
    prefix="/monitors", tags=["monitors"], responses={401: {"model": ErrorResponse}}
)


def _monitor_not_found() -> AppError:
    # Also for another user's monitor: its existence is not revealed
    return AppError(
        status.HTTP_404_NOT_FOUND, ErrorCode.MONITOR_NOT_FOUND, "Monitor not found"
    )


@router.post(
    "",
    response_model=MonitorRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("monitor_create", by="user"))],
    responses={
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
async def create_monitor(
    data: MonitorCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        return await MonitorService(session).create(user.id, data)
    except MonitorLimitExceededError:
        raise AppError(
            status.HTTP_409_CONFLICT,
            ErrorCode.MONITOR_LIMIT_REACHED,
            "Monitor limit reached",
        ) from None
    except InvalidMonitorURLError as e:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.URL_NOT_ALLOWED, str(e)
        ) from None
    except InvalidMonitorPatternError as e:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.INVALID_PATTERN, str(e)
        ) from None


@router.get("", response_model=list[MonitorRead])
async def list_monitors(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await MonitorService(session).list(user.id)


@router.get("/{monitor_id}", response_model=MonitorRead)
async def get_monitor(
    monitor_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        return await MonitorService(session).get(user.id, monitor_id)
    except MonitorNotFoundError:
        raise _monitor_not_found() from None


@router.patch("/{monitor_id}", response_model=MonitorRead)
async def update_monitor(
    monitor_id: uuid.UUID,
    data: MonitorUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        return await MonitorService(session).update(user.id, monitor_id, data)
    except MonitorNotFoundError:
        raise _monitor_not_found() from None
    except InvalidMonitorURLError as e:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.URL_NOT_ALLOWED, str(e)
        ) from None
    except InvalidMonitorPatternError as e:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.INVALID_PATTERN, str(e)
        ) from None


@router.delete("/{monitor_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_monitor(
    monitor_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        await MonitorService(session).delete(user.id, monitor_id)
    except MonitorNotFoundError:
        raise _monitor_not_found() from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
