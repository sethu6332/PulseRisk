import pytest_asyncio

from pulserisk.storage.database import engine


@pytest_asyncio.fixture(scope="session", autouse=True)
async def dispose_database_engine():
    """Clean up the shared async database engine after testing."""

    yield

    await engine.dispose()
