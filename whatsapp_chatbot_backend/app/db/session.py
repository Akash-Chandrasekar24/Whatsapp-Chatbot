import ssl
from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings

# Neon is reached over the internet: always TLS, and the server certificate and host name are checked (a default
# context does both), so nobody can sit in the middle. The local database needs neither.
_connect_args = {"ssl": ssl.create_default_context()} if settings.neon_database_url else {}

engine = create_async_engine(
    settings.database_url,
    connect_args=_connect_args,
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
