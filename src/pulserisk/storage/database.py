from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from pulserisk.config import get_database_ssl_config, get_database_url

engine_options = {
    "echo": False,
    "pool_pre_ping": True,
}
ssl_config = get_database_ssl_config()
if ssl_config is not None:
    engine_options["connect_args"] = {"ssl": ssl_config}

engine = create_async_engine(get_database_url(), **engine_options)

SessionFactory = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_session() -> AsyncIterator[AsyncSession]:
    """Provide an asynchronous database session."""

    async with SessionFactory() as session:
        yield session


async def close_database() -> None:
    """Dispose of the database connection pool."""

    await engine.dispose()
