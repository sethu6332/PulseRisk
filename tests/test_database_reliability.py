"""Database transaction, session lifecycle and concurrency regression tests."""

from __future__ import annotations

import asyncio
import uuid
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import text

from pulserisk.storage import database
from pulserisk.storage.database import SessionFactory


async def test_concurrent_database_sessions_are_isolated():
    async def read_value(value: int) -> int:
        async with SessionFactory() as session:
            return await session.scalar(
                text("SELECT CAST(:value AS INTEGER)"),
                {"value": value},
            )

    results = await asyncio.gather(*(read_value(value) for value in range(8)))
    assert results == list(range(8))


async def test_database_transaction_rolls_back_after_failure():
    table_name = f"pulserisk_rollback_{uuid.uuid4().hex}"
    async with SessionFactory() as session:
        with pytest.raises(RuntimeError, match="force rollback"):
            async with session.begin():
                await session.execute(
                    text(f"CREATE TEMP TABLE {table_name} (value integer)")
                )
                raise RuntimeError("force rollback")

        table_exists = await session.scalar(
            text("SELECT to_regclass(:table_name)"),
            {"table_name": f"pg_temp.{table_name}"},
        )

    assert table_exists is None


async def test_get_session_closes_request_session_after_dependency_finishes(
    monkeypatch,
):
    class FakeSession:
        closed = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            self.closed = True

    fake_session = FakeSession()

    class FakeFactory:
        def __call__(self):
            return fake_session

    monkeypatch.setattr(database, "SessionFactory", FakeFactory())
    dependency = database.get_session()

    yielded = await anext(dependency)
    assert yielded is fake_session
    assert fake_session.closed is False

    await dependency.aclose()
    assert fake_session.closed is True


async def test_close_database_disposes_shared_engine(monkeypatch):
    class FakeEngine:
        dispose = AsyncMock()

    fake_engine = FakeEngine()
    monkeypatch.setattr(database, "engine", fake_engine)

    await database.close_database()

    fake_engine.dispose.assert_awaited_once()
