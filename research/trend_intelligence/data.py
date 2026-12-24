"""Construct causal state first. Only outcomes() looks forward."""

import numpy as np
import pandas as pd
from config import BASE


def states(z, entry=1.25, exit_level=0.35, confirm=3):
    state = 0
    run = 0
    prior = 0
    result = []
    for v in z:
        goal = (
            1
            if v >= entry
            else -1
            if v <= -entry
            else state
            if state * v > exit_level
            else 0
        )
        run = run + 1 if goal == prior else 1
        prior = goal
        if run >= confirm:
            state = goal
        result.append(state)
    return np.array(result)


def features(d, entry=1.25):
    p = np.log(d.close)
    sigma = d.volatility_1h.clip(lower=1e-10)
    z = p.diff(30) / (np.sqrt(30) * sigma)
    side = pd.Series(states(z, entry), index=d.index)
    changed = side.ne(side.shift())
    age = side.groupby(changed.cumsum()).cumcount()
    m5 = p.diff(5) / (np.sqrt(5) * sigma)
    m15 = p.diff(15) / (np.sqrt(15) * sigma)
    w = np.arange(20) - 9.5
    slope = p.rolling(20).apply(lambda a: a @ w / (w @ w), raw=True) / sigma
    spread = (p.rolling(5).mean() - p.rolling(30).mean()) / sigma
    return d.assign(
        z=z,
        side=side,
        age=age,
        strength=z * side,
        m5=m5,
        m15=m15,
        slope=slope,
        spread=spread,
        aligned5=side * m5,
        aligned15=side * m15,
        aligned_slope=side * slope,
        aligned_spread=side * spread,
        drawback=np.where(side > 0, p.rolling(30).max() - p, p - p.rolling(30).min())
        / sigma,
        switches=changed.rolling(60).sum(),
        weak=(side * z <= 0.35).astype(int),
        transition=age < 3,
        episode=changed.cumsum(),
    )


def outcomes(d):
    last = d.groupby("episode").age.transform("max")
    event = d.episode.ne(d.episode.iloc[-1])
    return d.assign(
        event=event,
        remaining=last - d.age + event.astype(int),
        follow=np.arange(len(d))[::-1],
    )


def load(root, m):
    d = pd.read_csv(root / f"pr{m:02}.csv", parse_dates=["time"])
    assert d.time.diff().dropna().eq(pd.Timedelta(minutes=1)).all()
    assert len(d) == (21 if m == 12 else d.time.iloc[0].days_in_month) * 1440 - 2308
    assert (
        (d.time - pd.Timedelta(minutes=1)).dt.strftime("%Y-%m").eq(f"2026-{m:02}").all()
    )
    assert (
        np.isfinite(d[BASE + ["raw", "rank", "close"]]).all().all()
        and d["rank"].between(0, 1).all()
    )
    # Ignore initial unknown state until a sideways reset after warmup.
    x = features(d)
    valid = x.index >= 60
    # A sideways reset observed after warmup ensures the next entry has known age.
    known = (valid & x.side.eq(0)).cummax()
    x = outcomes(x).loc[known].copy()
    x.episode = m * 100000 + x.episode
    x["month"] = m
    assert x.notna().all().all()
    return d, x
