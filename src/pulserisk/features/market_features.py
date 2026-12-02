import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from pulserisk.market.candles import CandleSnapshot


@dataclass(frozen=True)
class MarketFeatures:
    symbol: str
    feature_time: object

    log_return_1m: float
    volatility_5m: float
    volatility_15m: float
    volatility_1h: float
    return_1h: float
    relative_volume_1m: float
    volume_imbalance_1m: float
    trade_count_ratio: float

    feature_version: str = "v1"


def compute_market_features(
    candles: Sequence[CandleSnapshot],
) -> MarketFeatures:
    """Calculate market features from 61 consecutive finalized 1m candles."""

    if len(candles) < 61:
        raise ValueError("At least 61 candles are required.")

    ordered = sorted(candles, key=lambda c: c.open_time)
    selected = ordered[-61:]

    first = selected[0]

    for previous, current in zip(selected, selected[1:], strict=False):
        if current.interval != "1m":
            raise ValueError("Only 1m candles are supported.")

        if current.symbol != first.symbol:
            raise ValueError("All candles must have the same symbol.")

        if current.open_time - previous.open_time != timedelta(minutes=1):
            raise ValueError("Candles must be consecutive.")

    if any(
        candle.interval != "1m" or not candle.is_finalized
        for candle in selected
    ):
        raise ValueError("All input candles must be finalized 1m candles.")

    if any(c.close <= 0 for c in selected):
        raise ValueError("Candle prices must be positive.")

    current = selected[-1]
    closes = [float(c.close) for c in selected]

    returns = [
        math.log(closes[i] / closes[i - 1])
        for i in range(1, len(closes))
    ]

    baseline_volumes = [
        float(c.volume) for c in selected[:-1]
    ]

    baseline_counts = [
        c.trade_count for c in selected[:-1]
    ]

    average_volume = statistics.fmean(baseline_volumes)
    average_count = statistics.fmean(baseline_counts)

    total_volume = current.buy_volume + current.sell_volume

    return MarketFeatures(
        symbol=current.symbol,
        feature_time=current.open_time + timedelta(minutes=1),
        log_return_1m=returns[-1],
        volatility_5m=statistics.pstdev(returns[-5:]),
        volatility_15m=statistics.pstdev(returns[-15:]),
        volatility_1h=statistics.pstdev(returns),
        return_1h=(closes[-1] / closes[0]) - 1,
        relative_volume_1m=(
            float(current.volume) / average_volume
            if average_volume > 0 else 0.0
        ),
        volume_imbalance_1m=(
            float(current.buy_volume - current.sell_volume)
            / float(total_volume)
            if total_volume > 0 else 0.0
        ),
        trade_count_ratio=(
            current.trade_count / average_count
            if average_count > 0 else 0.0
        ),
    )
