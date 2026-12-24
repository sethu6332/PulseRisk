"""Target alignment and prefix invariance, with no dependency on cached archives."""

import numpy as np
import pandas as pd
from train import COLUMNS, FEATURE_NAMES, month, segment


def fixture():
    n = 240
    x = pd.DataFrame(np.ones((n, len(FEATURE_NAMES))), columns=FEATURE_NAMES)
    x["time"] = pd.date_range("2026-07-02", periods=n, freq="min", tz="UTC")
    x["volatility_1h"] = 0.001
    x["close"] = np.exp(np.maximum(0, np.arange(n) - 80) * 0.001)
    return x


def test_labels_prefix_and_gap(tmp_path):
    x = fixture()
    d = segment(x)
    prefix = segment(x.iloc[:140])
    np.testing.assert_array_equal(
        prefix[list(COLUMNS)], d.iloc[: len(prefix)][list(COLUMNS)]
    )
    for h in (5, 15):
        np.testing.assert_array_equal(d[str(h)].iloc[:-h], d.current.iloc[h:])
        assert d[str(h)].iloc[-h:].isna().all()
    x.loc[140:, "close"] = x.close.iloc[140]
    x.drop(130).to_csv(tmp_path / "pr07.csv", index=False)
    prepared = month(tmp_path, 7)
    before = prepared[prepared.time < x.time[130]]
    assert before["5"].tail(5).isna().all() and before["15"].tail(15).isna().all()
    assert prepared.time.max() == x.time.iloc[-1]
