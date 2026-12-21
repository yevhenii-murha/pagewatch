import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.core.config import settings
from app.core.rate_limit import limiter
from app.db.base import Base
from app.db.session import get_session
from app.main import app


@pytest.fixture(scope="session")
async def engine():
    if not settings.test_database_url:
        pytest.fail("TEST_DATABASE_URL is not set in .env")
    engine = create_async_engine(settings.test_database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture(autouse=True)
def reset_rate_limits():
    # The limiter is one per process, so hits would leak between tests
    limiter.reset()


@pytest.fixture(autouse=True)
async def clean_tables(engine):
    async with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            await conn.execute(table.delete())


@pytest.fixture
async def client(engine):
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    async def override_get_session():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c
    app.dependency_overrides.clear()
