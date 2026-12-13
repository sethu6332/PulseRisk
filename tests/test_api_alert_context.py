from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from pulserisk.api.main import market_alert_context

BASE = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


class FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class FakeContextSession:
    def __init__(self, scalar_values, row_values):
        self.scalar_values = list(scalar_values)
        self.row_values = list(row_values)

    async def scalar(self, statement):
        return self.scalar_values.pop(0)

    async def scalars(self, statement):
        return FakeResult(self.row_values.pop(0))


def make_alert():
    return SimpleNamespace(
        id=41,
        symbol="BTCUSDT",
        model_score_id=91,
        feature_time=BASE,
        created_at=BASE,
        calibrated_score=0.996,
        alert_threshold=0.99,
        severity="high",
        status="open",
        evidence={"raw_score": 0.4},
    )


def make_linked_score():
    return SimpleNamespace(
        score=0.4,
        samples_seen=9001,
        model_name="online_iforest",
        model_version="1.0",
        feature_version="v1",
        feature_snapshot={"log_return_1m": 0.002},
        model_parameters={"random_state": 42},
    )


def make_candle():
    return SimpleNamespace(
        open_time=BASE - timedelta(minutes=1),
        open=100,
        high=105,
        low=99,
        close=103,
        volume=12,
        quote_volume=1200,
        buy_volume=8,
        sell_volume=4,
        trade_count=250,
    )


def make_score():
    return SimpleNamespace(
        feature_time=BASE,
        score=0.4,
        samples_seen=9001,
    )


@pytest.mark.asyncio
async def test_alert_context_returns_market_evidence():
    session = FakeContextSession(
        scalar_values=[make_alert(), make_linked_score()],
        row_values=[[make_candle()], [make_score()]],
    )

    result = await market_alert_context(
        "btcusdt",
        41,
        session,
        window_minutes=30,
    )

    assert result["symbol"] == "BTCUSDT"
    assert result["alert"]["id"] == 41

    assert result["window"]["start_time"] == BASE - timedelta(minutes=30)
    assert result["window"]["end_time"] == BASE + timedelta(minutes=30)

    assert result["linked_model_score"]["samples_seen"] == 9001
    assert result["linked_model_score"]["feature_snapshot"]["log_return_1m"] == 0.002

    assert len(result["candles"]) == 1
    assert result["candles"][0]["volume"] == 12.0

    assert len(result["scores"]) == 1
    assert result["scores"][0]["score"] == 0.4


@pytest.mark.asyncio
async def test_alert_context_returns_404_for_missing_alert():
    session = FakeContextSession(
        scalar_values=[None],
        row_values=[],
    )

    with pytest.raises(HTTPException) as error:
        await market_alert_context(
            "BTCUSDT",
            999,
            session,
        )

    assert error.value.status_code == 404
    assert error.value.detail == "Alert not found."
