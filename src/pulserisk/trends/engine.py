"""One-minute causal filter with durable hysteresis and a bounded rolling window."""

from collections import deque
from datetime import timedelta
from math import log, sqrt

from pulserisk.features.market_features import compute_market_features
from pulserisk.storage.models import TrendMinute

MINUTE = timedelta(minutes=1)
LABELS = {-1: "DOWNTREND", 0: "SIDEWAYS", 1: "UPTREND"}


def transition(z, previous):
    side = previous.side if previous else 0
    goal = 1 if z >= 1.25 else -1 if z <= -1.25 else side if side * z > 0.35 else 0
    run = previous.run + 1 if previous and previous.goal == goal else 1
    return (goal if run >= 3 else side), goal, run


def advance(window, history, model, replay):
    """history contains up to sixty consecutive decisions ending one minute ago."""
    f = compute_market_features(window)
    at = f.feature_time
    if history and history[-1].as_of + MINUTE != at:
        history.clear()
    prev = history[-1] if history else None
    p = [log(float(c.close)) for c in window[-31:]]
    sigma = max(f.volatility_1h, 1e-10)

    def momentum(h):
        return (p[-1] - p[-1 - h]) / (sqrt(h) * sigma)

    z = momentum(30)
    side, goal, run = transition(z, prev)
    same = prev is not None and side == prev.side
    start = prev.started_at if same else at
    ready = bool((prev and prev.ready) or (len(history) >= 60 and side == 0))
    row = TrendMinute(
        symbol=f.symbol,
        as_of=at,
        side=side,
        z=z,
        started_at=start,
        goal=goal,
        run=run,
        ready=ready,
        ended=False,
        replay=replay,
    )
    if prev and not same:
        prev.ended = True
    if ready and side and model and at > model.trained_through:
        slope = sum((i - 9.5) * v for i, v in enumerate(p[-20:])) / 665
        spread = sum(p[-5:]) / 5 - sum(p[-30:]) / 30
        switches = sum(r.started_at == r.as_of for r in list(history)[-59:]) + int(
            not same
        )
        x = dict(
            vars(f),
            side=side,
            age=(at - start) // MINUTE,
            strength=z * side,
            aligned5=side * momentum(5),
            aligned15=side * momentum(15),
            aligned_slope=side * slope / sigma,
            aligned_spread=side * spread / sigma,
            drawback=((max(p[-30:]) - p[-1]) if side > 0 else (p[-1] - min(p[-30:])))
            / sigma,
            switches=switches,
            weak=int(side * z <= 0.35),
        )
        row.p5, row.p15 = model.predict(at, x)
        row.version = model.version
    for h in (5, 15):
        if len(history) >= h:
            old = history[-h]
            if old.p5 is not None:
                setattr(old, f"survived{h}", old.started_at == start)
    history.append(row)
    return row


def replay_candles(candles, previous, model, live_from, now):
    history = deque(maxlen=60)
    for r in previous:
        if history and history[-1].as_of + MINUTE != r.as_of:
            history.clear()
        history.append(r)
    rows = []
    for i in range(60, len(candles)):
        at = candles[i].open_time + MINUTE
        if history and history[-1].as_of >= at:
            continue
        if candles[i].open_time - candles[i - 60].open_time != 60 * MINUTE:
            continue
        replay = at < live_from or now - at >= MINUTE
        rows.append(advance(candles[i - 60 : i + 1], history, model, replay))
    return rows
