"""Offline forecast at the end of a replay prefix. No future labels at inference."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from analysis import bounds
from config import TREND, H
from data import features, load
from models import hazard
from threadpoolctl import threadpool_limits


def predict(history, current):
    if (
        len(current) < 61
        or not current.time.diff().dropna().eq(pd.Timedelta(minutes=1)).all()
    ):
        raise ValueError("Need continuous finalized minute history")
    if history.time.max() >= current.time.min():
        raise ValueError("Overlapping training history")
    d = features(current.reset_index(drop=True))
    if not d.side.iloc[60:].eq(0).any():
        raise ValueError("Wait for a known sideways reset")
    row = d.tail(1)
    state = int(row.side.iloc[0])
    result = dict(
        time=str(row.time.iloc[0]),
        regime=["DOWNTREND", "SIDEWAYS", "UPTREND"][state + 1],
        z=float(row.z.iloc[0]),
    )
    if state:
        p, models = hazard(history[history.side != 0], row, "linear")
        result["age"] = int(row.age.iloc[0])
        result["survival"] = dict(zip(map(str, H), p[0].tolist(), strict=True))
        result["quantile_brackets"] = {}
        for q in [0.1, 0.5, 0.9]:
            hi = bounds(p, q)[0]
            result["quantile_brackets"][str(q)] = (
                None if np.isnan(hi) else (int(max([0, *H[H < hi]])), int(hi))
            )
        values = models[0][0].transform(row[TREND])[0] * models[0][1].coef_[0]
        result["five_minute_exit_logodds_contributions"] = {
            TREND[j]: float(values[j]) for j in np.argsort(-abs(values))[:5]
        }
    return result


if __name__ == "__main__":
    import json

    root = Path(sys.argv[1])
    train = pd.concat([load(root, m)[1] for m in range(7, 12)])
    now = pd.read_csv(root / "pr12.csv", parse_dates=["time"])
    if len(sys.argv) > 2:
        now = now[now.time <= pd.Timestamp(sys.argv[2])]
    with threadpool_limits(1):
        print(json.dumps(predict(train, now), indent=2))
