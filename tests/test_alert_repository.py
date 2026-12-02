from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from pulserisk.storage.alert_repository import (
    acknowledge_alert,
    create_alert,
    get_alert,
    get_recent_alerts,
    resolve_alert,
)


def sample_alert_data():
    return {
        "model_score_id": 100,
        "symbol": "BTCUSDT",
        "feature_time": datetime(2026, 12, 1, tzinfo=UTC),
        "calibrated_score": 0.995,
        "alert_threshold": 0.99,
        "severity": "critical",
        "evidence": {"raw_score": 0.35},
    }


@pytest.mark.asyncio
async def test_create_alert_success():
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = 1
    session.execute.return_value = result

    alert_id = await create_alert(session, **sample_alert_data())

    assert alert_id == 1
    session.execute.assert_awaited_once()

    statement = session.execute.await_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())

    assert "ON CONFLICT ON CONSTRAINT uq_market_alerts_model_score" in str(compiled)


@pytest.mark.asyncio
async def test_create_alert_duplicate():
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    session.execute.return_value = result

    alert_id = await create_alert(session, **sample_alert_data())

    assert alert_id is None


@pytest.mark.asyncio
async def test_create_alert_rejects_invalid_severity():
    session = AsyncMock()
    data = sample_alert_data()
    data["severity"] = "low"

    with pytest.raises(ValueError, match="Invalid alert severity"):
        await create_alert(session, **data)

    session.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_alert_rejects_invalid_score():
    session = AsyncMock()
    data = sample_alert_data()
    data["calibrated_score"] = 1.5

    with pytest.raises(ValueError, match="Calibrated score"):
        await create_alert(session, **data)

    session.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_alert():
    session = AsyncMock()
    expected = MagicMock()
    session.scalar.return_value = expected

    alert = await get_alert(session, alert_id=1)

    assert alert is expected
    session.scalar.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_recent_alerts():
    session = AsyncMock()
    expected = [MagicMock(), MagicMock()]
    result = MagicMock()
    result.all.return_value = expected
    session.scalars.return_value = result

    alerts = await get_recent_alerts(
        session,
        symbol="BTCUSDT",
        status="open",
        limit=10,
    )

    assert alerts == expected
    session.scalars.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_recent_alerts_rejects_invalid_limit():
    session = AsyncMock()

    with pytest.raises(ValueError, match="Limit"):
        await get_recent_alerts(session, limit=0)

    session.scalars.assert_not_awaited()


@pytest.mark.asyncio
async def test_acknowledge_alert():
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = 1
    session.execute.return_value = result

    acknowledged = await acknowledge_alert(session, alert_id=1)

    assert acknowledged is True
    session.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_resolve_alert():
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = 1
    session.execute.return_value = result

    resolved = await resolve_alert(session, alert_id=1)

    assert resolved is True
    session.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_acknowledge_missing_or_non_open_alert():
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    session.execute.return_value = result

    acknowledged = await acknowledge_alert(session, alert_id=999)

    assert acknowledged is False
