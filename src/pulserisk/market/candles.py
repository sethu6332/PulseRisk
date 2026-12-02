from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal

from pulserisk.schemas.market import BinanceSpotTrade

CandleInterval = Literal["1m", "5m", "15m", "1h"]

INTERVAL_SECONDS = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "1h": 3600,
}

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class CandleSnapshot:
    exchange: str
    market_type: str
    symbol: str
    interval: CandleInterval

    open_time: datetime
    close_time: datetime

    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal

    volume: Decimal
    quote_volume: Decimal
    buy_volume: Decimal
    sell_volume: Decimal

    trade_count: int
    is_finalized: bool = False


def _floor_time(
    timestamp: datetime,
    interval: CandleInterval,
) -> datetime:
    """Align a timestamp to its UTC candle boundary."""

    if timestamp.tzinfo is None:
        raise ValueError("Timestamp must be timezone-aware.")

    seconds = INTERVAL_SECONDS[interval]
    timestamp = timestamp.astimezone(UTC)

    elapsed = timestamp - EPOCH
    total_microseconds = (
        elapsed.days * 86_400_000_000
        + elapsed.seconds * 1_000_000
        + elapsed.microseconds
    )

    interval_microseconds = seconds * 1_000_000

    bucket_microseconds = (
        total_microseconds // interval_microseconds
    ) * interval_microseconds

    return EPOCH + timedelta(microseconds=bucket_microseconds)


def _close_time(
    open_time: datetime,
    interval: CandleInterval,
) -> datetime:
    """Return the inclusive candle close timestamp."""

    return (
        open_time
        + timedelta(seconds=INTERVAL_SECONDS[interval])
        - timedelta(milliseconds=1)
    )


def aggregate_trades_to_1m(
    trades: Sequence[BinanceSpotTrade],
    finalized: bool = False,
) -> list[CandleSnapshot]:
    """Aggregate individual trades into one-minute candles."""

    grouped = defaultdict(list)

    for trade in trades:
        open_time = _floor_time(trade.trade_time, "1m")

        key = (
            trade.exchange,
            trade.market_type,
            trade.symbol,
            open_time,
        )

        grouped[key].append(trade)

    candles = []

    for (
        exchange,
        market_type,
        symbol,
        open_time,
    ), group in grouped.items():

        ordered = sorted(
            group,
            key=lambda trade: (trade.trade_time, trade.trade_id),
        )

        candles.append(
            CandleSnapshot(
                exchange=exchange,
                market_type=market_type,
                symbol=symbol,
                interval="1m",
                open_time=open_time,
                close_time=_close_time(open_time, "1m"),
                open=ordered[0].price,
                high=max(t.price for t in ordered),
                low=min(t.price for t in ordered),
                close=ordered[-1].price,
                volume=sum(
                    (t.quantity for t in ordered),
                    Decimal("0"),
                ),
                quote_volume=sum(
                    (t.quote_quantity for t in ordered),
                    Decimal("0"),
                ),
                buy_volume=sum(
                    (
                        t.quantity
                        for t in ordered
                        if t.aggressor_side == "BUY"
                    ),
                    Decimal("0"),
                ),
                sell_volume=sum(
                    (
                        t.quantity
                        for t in ordered
                        if t.aggressor_side == "SELL"
                    ),
                    Decimal("0"),
                ),
                trade_count=len(ordered),
                is_finalized=finalized,
            )
        )

    return sorted(candles, key=lambda candle: candle.open_time)


def aggregate_minutes(
    minute_candles: Sequence[CandleSnapshot],
    interval: Literal["5m", "15m", "1h"],
) -> list[CandleSnapshot]:
    """Build higher-timeframe candles from one-minute candles."""

    groups = defaultdict(list)

    for candle in minute_candles:
        if candle.interval != "1m":
            raise ValueError("Input must contain only 1m candles.")

        open_time = _floor_time(candle.open_time, interval)

        key = (
            candle.exchange,
            candle.market_type,
            candle.symbol,
            open_time,
        )

        groups[key].append(candle)

    expected_minutes = INTERVAL_SECONDS[interval] // 60
    result = []

    for (
        exchange,
        market_type,
        symbol,
        open_time,
    ), group in groups.items():

        ordered = sorted(
            group,
            key=lambda candle: candle.open_time,
        )

        first = ordered[0]
        last = ordered[-1]

        is_complete = (
            len(ordered) == expected_minutes
            and all(
                candle.open_time
                == open_time + timedelta(minutes=i)
                for i, candle in enumerate(ordered)
            )
            and all(candle.is_finalized for candle in ordered)
        )

        result.append(
            CandleSnapshot(
                exchange=exchange,
                market_type=market_type,
                symbol=symbol,
                interval=interval,
                open_time=open_time,
                close_time=_close_time(open_time, interval),
                open=first.open,
                high=max(c.high for c in ordered),
                low=min(c.low for c in ordered),
                close=last.close,
                volume=sum(
                    (c.volume for c in ordered),
                    Decimal("0"),
                ),
                quote_volume=sum(
                    (c.quote_volume for c in ordered),
                    Decimal("0"),
                ),
                buy_volume=sum(
                    (c.buy_volume for c in ordered),
                    Decimal("0"),
                ),
                sell_volume=sum(
                    (c.sell_volume for c in ordered),
                    Decimal("0"),
                ),
                trade_count=sum(
                    c.trade_count for c in ordered
                ),
                is_finalized=is_complete,
            )
        )

    return sorted(result, key=lambda candle: candle.open_time)
