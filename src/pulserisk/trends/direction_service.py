"""Catch up bounded direction batches, including sideways and restart outcomes."""

import numpy as np
from sqlalchemy import select

from pulserisk.features.market_features import compute_market_features
from pulserisk.storage.models import DirectionForecast as Forecast
from pulserisk.storage.models import TrendMinute
from pulserisk.trends.direction import (
    FEATURE_NAMES,
    load_direction,
    matrix,
    probabilities,
)
from pulserisk.trends.engine import MINUTE


def vector(window, states):
    """Only use the 66 candles and 60 states up to this origin."""
    row = states[-1]
    f = compute_market_features(window[-61:])
    old = compute_market_features(window[:-5])
    return matrix(
        np.array([[getattr(f, key) for key in FEATURE_NAMES]]),
        np.log([[float(c.close) for c in window[-31:]]]),
        *[
            np.array([value])
            for value in (
                row.side,
                (row.as_of - row.started_at) // MINUTE,
                row.z,
                sum(r.started_at == r.as_of for r in states),
                row.goal,
                row.run,
                old.relative_volume_1m,
            )
        ],
    )


async def sync_direction(session, symbol, now, live_from):
    from pulserisk.trends.service import finalized

    saved = (
        await session.scalars(
            select(Forecast)
            .where(Forecast.symbol == symbol)
            .order_by(Forecast.as_of.desc())
            .limit(15)
        )
    ).all()
    model = load_direction()
    since = max(model["cutoff"], saved[0].as_of) if saved else model["cutoff"]
    latest = await session.scalar(
        select(TrendMinute.as_of)
        .where(
            TrendMinute.symbol == symbol,
            TrendMinute.ready.is_(True),
            TrendMinute.as_of > since,
            TrendMinute.as_of <= now,
        )
        .order_by(TrendMinute.as_of.desc())
        .limit(1)
    )
    if not latest:
        return
    start = max(since + MINUTE, latest - 719 * MINUTE)
    states = (
        await session.scalars(
            select(TrendMinute)
            .where(
                TrendMinute.symbol == symbol,
                TrendMinute.as_of >= start - 59 * MINUTE,
                TrendMinute.as_of <= latest,
            )
            .order_by(TrendMinute.as_of)
        )
    ).all()
    candles = list(
        reversed(
            (
                await session.scalars(
                    finalized(symbol, latest).limit((latest - start) // MINUTE + 66)
                )
            ).all()
        )
    )
    by_close = {c.open_time + MINUTE: i for i, c in enumerate(candles)}
    batch = []
    for i, r in enumerate(states):
        j = by_close.get(r.as_of, -1)
        if not r.ready or r.as_of < start or i < 59 or j < 65:
            continue
        if (
            states[i - 59].as_of != r.as_of - 59 * MINUTE
            or candles[j - 65].open_time != r.as_of - 66 * MINUTE
        ):
            continue
        batch.append((r, vector(candles[j - 65 : j + 1], states[i - 59 : i + 1])))
    if not batch:
        return
    x = np.vstack([v for _, v in batch])
    probs = {int(h): probabilities(spec, x) for h, spec in model["models"].items()}
    for p in probs.values():
        if not np.isfinite(p).all() or not np.allclose(p.sum(axis=1), 1):
            raise ValueError("Invalid direction probabilities")
    past = {r.as_of: r for r in saved}
    for i, (r, _) in enumerate(batch):
        at = r.as_of
        row = Forecast(
            symbol=symbol,
            as_of=at,
            version=model["version"],
            current_state=r.side + 1,
            replay=r.replay or at < live_from or now - at >= MINUTE,
            probabilities5=probs[5][i].tolist(),
            probabilities15=probs[15][i].tolist(),
        )
        session.add(row)
        past[at] = row
        # A different episode is allowed. A missing intervening minute is not.
        for h in (5, 15):
            origin = past.get(at - h * MINUTE)
            if origin is not None:
                setattr(origin, f"actual{h}", r.side + 1)
