from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, rate_limit
from app.core.errors import AppError, ErrorCode, ErrorResponse
from app.db.session import get_session
from app.models.user import User
from app.schemas.user import (
    LoginRequest,
    RefreshRequest,
    TokenPair,
    UserCreate,
    UserRead,
    UserUpdate,
)
from app.services.auth_service import (
    AuthService,
    EmailAlreadyRegisteredError,
    InvalidCredentialsError,
    InvalidTokenError,
)

router = APIRouter(
    prefix="/auth", tags=["auth"], responses={401: {"model": ErrorResponse}}
)


@router.post(
    "/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("register", by="ip"))],
    responses={429: {"model": ErrorResponse}},
)
async def register(data: UserCreate, session: AsyncSession = Depends(get_session)):
    try:
        return await AuthService(session).register(data.email, data.password)
    except EmailAlreadyRegisteredError:
        raise AppError(
            status.HTTP_409_CONFLICT, ErrorCode.EMAIL_TAKEN, "Email already registered"
        ) from None


@router.post(
    "/login",
    response_model=TokenPair,
    dependencies=[Depends(rate_limit("login", by="ip"))],
    responses={429: {"model": ErrorResponse}},
)
async def login(data: LoginRequest, session: AsyncSession = Depends(get_session)):
    try:
        access, refresh = await AuthService(session).login(data.email, data.password)
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED,
            ErrorCode.INVALID_CREDENTIALS,
            "Invalid email or password",
        ) from None
    return TokenPair(access_token=access, refresh_token=refresh)


@router.post("/refresh", response_model=TokenPair)
async def refresh(data: RefreshRequest, session: AsyncSession = Depends(get_session)):
    try:
        access, refresh = await AuthService(session).refresh(data.refresh_token)
    except InvalidTokenError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED,
            ErrorCode.INVALID_TOKEN,
            "Invalid or expired token",
        ) from None
    return TokenPair(access_token=access, refresh_token=refresh)


@router.get("/me", response_model=UserRead)
async def me(current_user: User = Depends(get_current_user)):
    return current_user


@router.patch("/me", response_model=UserRead)
async def update_me(
    data: UserUpdate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await AuthService(session).update_language(current_user, data.language)
