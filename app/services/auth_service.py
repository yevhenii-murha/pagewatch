import jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.user import User
from app.repositories.user_repository import UserRepository


class InvalidCredentialsError(Exception):
    pass


class InvalidTokenError(Exception):
    pass


class EmailAlreadyRegisteredError(Exception):
    pass


class AuthService:
    def __init__(self, session: AsyncSession):
        self.users = UserRepository(session)

    async def register(self, email: str, password: str) -> User:
        email = email.lower()
        if await self.users.get_by_email(email):
            raise EmailAlreadyRegisteredError
        return await self.users.create(email, hash_password(password))

    async def login(self, email: str, password: str) -> tuple[str, str]:
        user = await self.users.get_by_email(email.lower())
        if not user or not verify_password(password, user.password_hash):
            raise InvalidCredentialsError
        if not user.is_active:
            raise InvalidCredentialsError
        return create_access_token(user.id), create_refresh_token(user.id)

    async def refresh(self, refresh_token: str) -> tuple[str, str]:
        user = await self._user_from_token(refresh_token, "refresh")
        return create_access_token(user.id), create_refresh_token(user.id)

    async def get_user_by_access_token(self, token: str) -> User:
        return await self._user_from_token(token, "access")

    async def _user_from_token(self, token: str, token_type: str) -> User:
        try:
            user_id = decode_token(token, token_type)
        except (jwt.InvalidTokenError, ValueError):
            raise InvalidTokenError from None
        user = await self.users.get_by_id(user_id)
        if not user or not user.is_active:
            raise InvalidTokenError
        return user

    async def update_language(self, user: User, language: str) -> User:
        user.language = language
        return await self.users.save(user)
