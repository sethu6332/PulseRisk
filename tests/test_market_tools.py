from datetime import datetime

import pytest
from sqlalchemy import select

from pulserisk.assistant.market_tools import (
    compare_incidents,
    get_alerts,
    get_incident_detail,
    get_incidents,
)
from pulserisk.storage.models import MarketIncidentRecord


@pytest.mark.asyncio
async def test_market_tools_are_read_only_and_use_parameterized_selects(monkeypatch):
    class FakeResult:
        def all(self):
            return []

    class FakeSession:
        def __init__(self):
            self.statements = []
            self.mutations = 0

        async def scalars(self, statement):
            self.statements.append(statement)
            return FakeResult()

        async def scalar(self, statement):
            self.statements.append(statement)
            return None

    session = FakeSession()
    await get_incidents(session, "btcusdt", severity="critical", limit=5)
    await get_alerts(session, "BTCUSDT", status="open", limit=10)
    await compare_incidents(session, "BTCUSDT", [1, 2])
    assert len(session.statements) == 3
    statement_type = type(select(MarketIncidentRecord))
    assert all(
        isinstance(statement, statement_type)
        for statement in session.statements
    )
    assert session.mutations == 0


@pytest.mark.asyncio
async def test_incident_detail_does_not_return_an_unscoped_alert_set():
    class EmptyResult:
        def all(self):
            return []

    class FakeSession:
        def __init__(self):
            self.statements = []

        async def scalar(self, statement):
            self.statements.append(statement)
            return None

        async def scalars(self, statement):
            self.statements.append(statement)
            return EmptyResult()

    session = FakeSession()
    assert await get_incident_detail(session, 100) is None
    assert len(session.statements) == 1


@pytest.mark.asyncio
async def test_market_tool_parameters_are_validated():
    class NoopSession:
        async def scalars(self, statement):
            class Empty:
                def all(self):
                    return []
            return Empty()

    with pytest.raises(ValueError, match="timezone-aware"):
        await get_incidents(
            NoopSession(),
            "BTCUSDT",
            since=datetime(2026, 12, 12),
        )
    with pytest.raises(ValueError, match="between 1 and 100"):
        await get_alerts(NoopSession(), "BTCUSDT", limit=500)


@pytest.mark.asyncio
async def test_market_tools_reject_sql_injection_symbols_before_database_access():
    class RecordingSession:
        called = False

        async def scalars(self, statement):
            self.called = True
            raise AssertionError("invalid symbol reached the database")

    session = RecordingSession()
    with pytest.raises(ValueError, match="Invalid market symbol"):
        await get_incidents(
            session,
            "BTCUSDT' OR 1=1 --",
            limit=10,
        )
    assert session.called is False


@pytest.mark.asyncio
async def test_assistant_market_tool_dispatch_rejects_unapproved_tool_names():
    from types import SimpleNamespace

    from pulserisk.assistant.market_tools import execute_market_tool

    class RecordingSession:
        called = False

        async def scalars(self, statement):
            self.called = True
            raise AssertionError("unapproved tool attempted database access")

    session = RecordingSession()
    intent = SimpleNamespace(market_tool="execute_shell")

    with pytest.raises(ValueError, match="No approved market tool"):
        await execute_market_tool(session, intent)

    assert session.called is False
