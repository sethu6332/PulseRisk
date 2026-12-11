from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from pulserisk.api.main import market_features

NOW = datetime.now(UTC)


class FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class FakeFeatureSession:
    def __init__(self, rows):
        self.rows = rows

    async def execute(self, statement):
        self.statement = statement
        return FakeResult(self.rows)


def make_pair(minutes_ago, *, log_return, relative_volume, close):
    feature_time = NOW - timedelta(minutes=minutes_ago)
    feature = SimpleNamespace(
        exchange="binance",
        market_type="spot",
        symbol="BTCUSDT",
        feature_time=feature_time,
        feature_version="v1",
        log_return_1m=log_return,
        volatility_5m=0.0002,
        volatility_15m=0.0003,
        volatility_1h=0.0004,
        return_1h=0.002,
        relative_volume_1m=relative_volume,
        volume_imbalance_1m=0.12,
        trade_count_ratio=1.1,
    )
    candle = SimpleNamespace(
        open_time=feature_time - timedelta(minutes=1),
        close_time=feature_time - timedelta(milliseconds=1),
        close=close,
        high=close + 15,
        low=close - 15,
        is_finalized=True,
    )
    return feature, candle


@pytest.mark.asyncio
async def test_feature_endpoint_counts_triggers_and_joins_exact_candle_price():
    older = make_pair(
        5,
        log_return=0.004,
        relative_volume=2.0,
        close=65000.0,
    )
    latest = make_pair(
        1,
        log_return=0.001,
        relative_volume=3.5,
        close=65100.0,
    )
    session = FakeFeatureSession([latest, older])

    result = await market_features(
        "btcusdt",
        session,
        window="24h",
        feature="log_return_1m",
        limit=200,
    )

    features = {item["key"]: item for item in result["features"]}
    price_move = features["log_return_1m"]
    volume = features["relative_volume_1m"]

    assert result["symbol"] == "BTCUSDT"
    assert result["timezone"] == "UTC"
    assert price_move["latest_value"] == 0.001
    assert price_move["latest_price"] == 65100.0
    assert price_move["triggered_today"] == 1
    assert price_move["triggered_in_window"] == 1
    assert volume["latest_value"] == 3.5
    assert volume["latest_triggered"] is True
    assert volume["triggered_today"] == 1

    assert result["history_count"] == 1
    assert result["history"][0]["feature_time"] == older[0].feature_time
    assert result["history"][0]["price"] == 65000.0
    assert result["history"][0]["high"] == 65015.0


@pytest.mark.asyncio
async def test_feature_endpoint_rejects_unknown_feature():
    session = FakeFeatureSession([])

    with pytest.raises(HTTPException) as error:
        await market_features(
            "BTCUSDT",
            session,
            window="24h",
            feature="not_a_feature",
        )

    assert error.value.status_code == 400
