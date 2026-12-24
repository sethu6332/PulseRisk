"""Replay one Binance monthly spot archive independently, without database access."""

import sys
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd

from pulserisk.detection.calibration import OnlineScoreCalibrator
from pulserisk.detection.online_iforest import FEATURE_NAMES, OnlineMarketDetector
from pulserisk.features.market_features import compute_market_features
from pulserisk.market.candles import CandleSnapshot


def replay(source, out):
    start = time.time()
    df = pd.read_csv(source, header=None, dtype=str)
    assert np.all(np.diff(df[0].astype("int64")) == 60000000)
    model = OnlineMarketDetector()
    cal = OnlineScoreCalibrator()
    candles = []
    rows = []
    for i, r in enumerate(df.itertuples(index=False, name=None)):
        t = datetime.fromtimestamp(int(r[0]) / 1e6, UTC)
        v, b = Decimal(r[5]), Decimal(r[9])
        candles.append(
            CandleSnapshot(
                "binance",
                "spot",
                "BTCUSDT",
                "1m",
                t,
                t + timedelta(minutes=1, microseconds=-1),
                *map(Decimal, r[1:5]),
                v,
                Decimal(r[7]),
                b,
                v - b,
                int(r[8]),
                True,
            )
        )
        if i < 60:
            continue
        f = compute_market_features(candles[-61:])
        if i == 60:
            history = []
        if i < 2108:
            history.append(f)
            if i == 2107:
                model.bootstrap(history)
            continue
        raw = model.process(f).score
        rank = (
            cal.calibrator.transform_partial(raw) if cal.samples_seen >= 200 else np.nan
        )
        cal.fit([raw])
        rows.append(
            [f.feature_time, *map(float, r[1:5]), *model.prepare_features(f), raw, rank]
        )
        if i == 2200 or i % 5000 == 0:
            print(i, time.time() - start, flush=True)
    pd.DataFrame(
        rows,
        columns=["time", "open", "high", "low", "close", *FEATURE_NAMES, "raw", "rank"],
    ).dropna().to_csv(out, index=False)


if __name__ == "__main__":
    replay(*sys.argv[1:])
