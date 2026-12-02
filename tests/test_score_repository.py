from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from pulserisk.storage.score_repository import (
    get_model_score,
    get_recent_model_scores,
    insert_model_score,
)


def sample_score_data():
    return {
        "exchange": "binance",
        "market_type": "spot",
        "symbol": "BTCUSDT",
        "feature_time": datetime(2026, 12, 1, tzinfo=UTC),
        "model_name": "online_iforest",
        "model_version": "1.0",
        "feature_version": "v1",
        "score": 0.85,
        "samples_seen": 100,
        "feature_snapshot": {"log_return_1m": 0.02},
        "model_parameters": {"num_trees": 100},
    }


@pytest.mark.asyncio
async def test_insert_model_score_success():
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = 1
    session.execute.return_value = result

    inserted = await insert_model_score(session, **sample_score_data())

    assert inserted is True
    session.execute.assert_awaited_once()

    statement = session.execute.await_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())

    assert "ON CONFLICT ON CONSTRAINT uq_model_scores_identity" in str(compiled)


@pytest.mark.asyncio
async def test_insert_model_score_duplicate():
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    session.execute.return_value = result

    inserted = await insert_model_score(session, **sample_score_data())

    assert inserted is False


@pytest.mark.asyncio
async def test_get_model_score():
    session = AsyncMock()
    expected = MagicMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = expected
    session.execute.return_value = result

    data = sample_score_data()
    score = await get_model_score(
        session,
        exchange=data["exchange"],
        market_type=data["market_type"],
        symbol=data["symbol"],
        feature_time=data["feature_time"],
        model_name=data["model_name"],
        model_version=data["model_version"],
    )

    assert score is expected
    session.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_model_score_not_found():
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    session.execute.return_value = result

    data = sample_score_data()
    score = await get_model_score(
        session,
        exchange=data["exchange"],
        market_type=data["market_type"],
        symbol=data["symbol"],
        feature_time=data["feature_time"],
        model_name=data["model_name"],
        model_version=data["model_version"],
    )

    assert score is None


@pytest.mark.asyncio
async def test_get_recent_model_scores():
    session = AsyncMock()
    expected = [MagicMock(), MagicMock()]
    result = MagicMock()
    result.scalars.return_value.all.return_value = expected
    session.execute.return_value = result

    scores = await get_recent_model_scores(
        session,
        symbol="BTCUSDT",
        limit=10,
    )

    assert scores == expected


@pytest.mark.asyncio
async def test_get_recent_model_scores_rejects_invalid_limit():
    session = AsyncMock()

    with pytest.raises(ValueError):
        await get_recent_model_scores(
            session,
            symbol="BTCUSDT",
            limit=0,
        )

    session.execute.assert_not_awaited()
