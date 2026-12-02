from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from pulserisk.features.market_features import compute_market_features
from pulserisk.market.candles import CandleSnapshot


def make_candles(count=61):
    start = datetime(2026, 1, 1, tzinfo=UTC)

    return [
        CandleSnapshot(
            exchange="binance",
            market_type="spot",
            symbol="BTCUSDT",
            interval="1m",
            open_time=start + timedelta(minutes=i),
            close_time=start + timedelta(minutes=i + 1)
            - timedelta(milliseconds=1),
            open=Decimal("100"),
            high=Decimal("102"),
            low=Decimal("99"),
            close=Decimal(str(100 + i)),
            volume=Decimal("10") if i < 60 else Decimal("30"),
            quote_volume=Decimal("1000"),
            buy_volume=Decimal("20") if i == 60 else Decimal("6"),
            sell_volume=Decimal("10") if i == 60 else Decimal("4"),
            trade_count=20 if i < 60 else 40,
            is_finalized=True,
        )
        for i in range(count)
    ]


def test_feature_calculation():
    features = compute_market_features(make_candles())

    assert features.symbol == "BTCUSDT"
    assert features.relative_volume_1m == 3.0
    assert features.volume_imbalance_1m == pytest.approx(1 / 3)
    assert features.trade_count_ratio == 2.0
    assert features.return_1h == pytest.approx(160 / 100 - 1)


def test_insufficient_history_is_rejected():
    with pytest.raises(ValueError):
        compute_market_features(make_candles(60))


def test_unfinalized_candles_are_rejected():
    candles = make_candles()
    candles[-1] = CandleSnapshot(
        **{**candles[-1].__dict__, "is_finalized": False}
    )

    with pytest.raises(ValueError):
        compute_market_features(candles)


def test_missing_minute_is_rejected():
    candles = make_candles()
    candles.pop(20)

    with pytest.raises(ValueError):
        compute_market_features(candles)


def test_invalid_prices_are_rejected():
    candles = make_candles()
    candles[-1] = CandleSnapshot(
        **{**candles[-1].__dict__, "close": Decimal("0")}
    )

    with pytest.raises(ValueError):
        compute_market_features(candles)
