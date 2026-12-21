import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.errors import AppError, ErrorCode, ErrorResponse
from app.db.session import get_session
from app.models.user import User
from app.schemas.change import ChangeRead, ChangeSummary
from app.services.change_service import (
    ChangeNotFoundError,
    ChangeService,
    MonitorNotFoundError,
)

router = APIRouter(tags=["changes"], responses={401: {"model": ErrorResponse}})


@router.get("/monitors/{monitor_id}/changes", response_model=list[ChangeSummary])
async def list_changes(
    monitor_id: uuid.UUID,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        return await ChangeService(session).list_for_monitor(
            user.id, monitor_id, limit, offset
        )
    except MonitorNotFoundError:
        raise AppError(
            status.HTTP_404_NOT_FOUND, ErrorCode.MONITOR_NOT_FOUND, "Monitor not found"
        ) from None


@router.get("/changes/{change_id}", response_model=ChangeRead)
async def get_change(
    change_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        return await ChangeService(session).get(user.id, change_id)
    except ChangeNotFoundError:
        raise AppError(
            status.HTTP_404_NOT_FOUND, ErrorCode.CHANGE_NOT_FOUND, "Change not found"
        ) from None
