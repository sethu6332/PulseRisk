"""Bounded window statistics for Binance spot surveillance."""

import math
from datetime import timedelta

from sqlalchemy import func, select

from pulserisk.storage.models import Candle, MarketAlertRecord, ModelScoreRecord


def candle_statistics(rows):
    """Non-annualized close-to-close realized volatility over contiguous minutes."""
    buy = sum(float(r.buy_volume) for r in rows)
    sell = sum(float(r.sell_volume) for r in rows)
    volumes = [float(r.volume) for r in rows]
    pairs = list(zip(rows, rows[1:], strict=False))
    gaps = sum(b.open_time - a.open_time != timedelta(minutes=1) for a, b in pairs)
    valid = len(rows) >= 3 and not gaps and all(r.close > 0 for r in rows)
    rv = (
        math.sqrt(sum(math.log(float(b.close / a.close)) ** 2 for a, b in pairs))
        if valid
        else None
    )
    return dict(
        minutes_observed=len(rows),
        internal_gaps=gaps,
        realized_volatility_pct=100 * rv if valid else None,
        buy_sell_imbalance_pct=100 * (buy - sell) / (buy + sell)
        if buy + sell
        else None,
        peak_to_mean_volume_ratio=max(volumes) * len(rows) / sum(volumes)
        if len(rows) > 1 and sum(volumes)
        else None,
    )


async def window_statistics(session, symbol, start, end):
    c = Candle
    stmt = (
        select(c.open_time, c.close, c.volume, c.buy_volume, c.sell_volume)
        .where(
            c.exchange == "binance",
            c.market_type == "spot",
            c.symbol == symbol,
            c.interval == "1m",
            c.is_finalized.is_(True),
            c.open_time >= start,
            c.open_time < end,
        )
        .order_by(c.open_time)
        .limit(14401)
    )
    rows = (await session.execute(stmt)).all()
    result = (
        candle_statistics(rows)
        if len(rows) <= 14400
        else {"minute_statistics": "unavailable above 14400 samples"}
    )
    a = MarketAlertRecord
    distribution = (
        await session.execute(
            select(a.severity, func.count(), func.avg(a.calibrated_score))
            .where(a.symbol == symbol, a.feature_time >= start, a.feature_time < end)
            .group_by(a.severity)
        )
    ).all()
    result["alerts_by_severity"] = {
        level: dict(count=n, mean_calibrated_score=float(avg))
        for level, n, avg in distribution
    }
    result["alerts_per_hour"] = (
        sum(r[1] for r in distribution) * 3600 / (end - start).total_seconds()
    )
    s = ModelScoreRecord
    scores = (
        await session.execute(
            select(
                func.count(), func.avg(s.score), func.min(s.score), func.max(s.score)
            ).where(
                s.exchange == "binance",
                s.market_type == "spot",
                s.symbol == symbol,
                s.feature_time >= start,
                s.feature_time < end,
            )
        )
    ).one()
    result["raw_scores"] = dict(
        zip(("count", "mean", "min", "max"), scores, strict=True)
    )
    return result
