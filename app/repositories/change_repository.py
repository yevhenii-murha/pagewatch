from sqlalchemy.ext.asyncio import AsyncSession

from app.models.change import Change


class ChangeRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, change: Change) -> Change:
        self.session.add(change)
        await self.session.flush()
        return change
