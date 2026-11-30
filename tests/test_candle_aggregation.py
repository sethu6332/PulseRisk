from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from pulserisk.market.candles import (
    CandleSnapshot,
    aggregate_minutes,
    aggregate_trades_to_1m,
)
from pulserisk.schemas.market import BinanceSpotTrade


def make_trade(
    trade_id: int,
    timestamp: int,
    price: str,
    quantity: str,
    buyer_is_maker: bool,
) -> BinanceSpotTrade:
    return BinanceSpotTrade.model_validate({
        "e": "trade",
        "E": timestamp,
        "s": "BTCUSDT",
        "t": trade_id,
        "p": price,
        "q": quantity,
        "T": timestamp,
        "m": buyer_is_maker,
        "M": True,
    })


def make_minute_candles(count: int) -> list[CandleSnapshot]:
    start = datetime(2026, 1, 1, tzinfo=UTC)

    return [
        CandleSnapshot(
            exchange="binance",
            market_type="spot",
            symbol="BTCUSDT",
            interval="1m",
            open_time=start + timedelta(minutes=i),
            close_time=(
                start + timedelta(minutes=i + 1)
                - timedelta(milliseconds=1)
            ),
            open=Decimal("100"),
            high=Decimal("110"),
            low=Decimal("90"),
            close=Decimal(str(100 + i)),
            volume=Decimal("2"),
            quote_volume=Decimal("200"),
            buy_volume=Decimal("1"),
            sell_volume=Decimal("1"),
            trade_count=2,
            is_finalized=True,
        )
        for i in range(count)
    ]


def test_one_minute_ohlcv():
    trades = [
        make_trade(1, 1767225601000, "100", "2", False),
        make_trade(2, 1767225602000, "110", "3", True),
        make_trade(3, 1767225603000, "95", "1", False),
    ]

    candle = aggregate_trades_to_1m(trades)[0]

    assert candle.open == Decimal("100")
    assert candle.high == Decimal("110")
    assert candle.low == Decimal("95")
    assert candle.close == Decimal("95")
    assert candle.volume == Decimal("6")
    assert candle.quote_volume == Decimal("625")
    assert candle.buy_volume == Decimal("3")
    assert candle.sell_volume == Decimal("3")
    assert candle.trade_count == 3


def test_trades_create_separate_minute_candles():
    trades = [
        make_trade(1, 1767225601000, "100", "1", False),
        make_trade(2, 1767225661000, "105", "1", True),
    ]

    candles = aggregate_trades_to_1m(trades)

    assert len(candles) == 2
    assert candles[0].open_time != candles[1].open_time


def test_minute_candle_finalization():
    trade = make_trade(
        1, 1767225601000, "100", "1", False
    )

    provisional = aggregate_trades_to_1m([trade])
    finalized = aggregate_trades_to_1m(
        [trade],
        finalized=True,
    )

    assert provisional[0].is_finalized is False
    assert finalized[0].is_finalized is True


@pytest.mark.parametrize(
    ("interval", "count"),
    [("5m", 5), ("15m", 15), ("1h", 60)],
)
def test_higher_timeframe_aggregation(interval, count):
    minute_candles = make_minute_candles(count)

    result = aggregate_minutes(minute_candles, interval)

    assert len(result) == 1
    assert result[0].interval == interval
    assert result[0].volume == Decimal(str(count * 2))
    assert result[0].trade_count == count * 2
    assert result[0].is_finalized is True


def test_incomplete_higher_timeframe_is_not_finalized():
    result = aggregate_minutes(
        make_minute_candles(3),
        "5m",
    )

    assert result[0].is_finalized is False


def test_missing_minute_prevents_finalization():
    candles = make_minute_candles(5)
    candles.pop(2)

    result = aggregate_minutes(candles, "5m")

    assert result[0].is_finalized is False


def test_higher_timeframe_rejects_wrong_candle_interval():
    candles = make_minute_candles(5)

    wrong = CandleSnapshot(
        **{
            **candles[0].__dict__,
            "interval": "5m",
        }
    )

    with pytest.raises(ValueError):
        aggregate_minutes([wrong], "15m")


def test_decimal_precision_is_preserved():
    trade = make_trade(
        1, 1767225601000, "65000.12345678", "0.00012345", False
    )

    candle = aggregate_trades_to_1m([trade])[0]

    assert candle.open == Decimal("65000.12345678")
    assert candle.volume == Decimal("0.00012345")
