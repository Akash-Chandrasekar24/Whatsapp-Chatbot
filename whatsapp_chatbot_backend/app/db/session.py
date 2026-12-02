from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings

engine = create_async_engine(
    settings.database_url,
    pool_pre_ping=True,  # test a connection before using it; drops dead ones
    pool_size=5,
    max_overflow=10,
)

# expire_on_commit=False: objects stay readable after commit, which matters in
# async code, where lazily reloading attributes is not allowed.
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session


async def check_database_connection() -> None:
    """Raise an exception if PostgreSQL is not reachable."""
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
