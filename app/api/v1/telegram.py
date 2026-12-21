from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, rate_limit
from app.core.config import settings
from app.core.errors import ErrorResponse
from app.db.session import get_session
from app.models.user import User
from app.schemas.telegram import LinkCodeRead
from app.services.telegram_link_service import create_link_code, unlink

router = APIRouter(
    prefix="/telegram", tags=["telegram"], responses={401: {"model": ErrorResponse}}
)


@router.post(
    "/link-code",
    response_model=LinkCodeRead,
    dependencies=[Depends(rate_limit("link_code", by="user"))],
    responses={429: {"model": ErrorResponse}},
)
async def issue_link_code(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    code = await create_link_code(session, user.id)
    # An empty TELEGRAM_BOT_USERNAME= in .env arrives as "", not None
    username = settings.telegram_bot_username
    return LinkCodeRead(
        code=code,
        expires_in_seconds=settings.telegram_link_code_ttl_seconds,
        link=f"https://t.me/{username}?start={code}" if username else None,
    )


@router.delete("/link", status_code=status.HTTP_204_NO_CONTENT)
async def delete_link(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    await unlink(session, user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
