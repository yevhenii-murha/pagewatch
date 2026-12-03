from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models.user import User
from app.repositories.user_repository import UserRepository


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
