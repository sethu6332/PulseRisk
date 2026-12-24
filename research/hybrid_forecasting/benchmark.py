"""Expanding monthly fits. Inputs are replay_month.py outputs."""

import json
import sys
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from pulserisk.detection.online_iforest import FEATURE_NAMES

here = Path(__file__).resolve().parent
cfg = json.loads((here / "config.json").read_text())
base = list(FEATURE_NAMES)
hybrid = base + ["raw", "rank"]
H = cfg["horizons"]


def load(root, m):
    d = pd.read_csv(root / f"pr{m:02}.csv", parse_dates=["time"])
    assert (d.time - pd.Timedelta(minutes=1)).dt.month.eq(
        m
    ).all() and d.time.dt.year.eq(2026).all()
    assert d.time.diff().dropna().eq(pd.Timedelta(minutes=1)).all()
    assert len(d) == (21 if m == 12 else d.time.iloc[0].days_in_month) * 1440 - 2308
    assert d["rank"].between(0, 1).all()
    r = np.log(d.close).diff()
    for h in H:
        d[str(h)] = 10000 * np.sqrt(r.pow(2).rolling(h).sum().shift(-h))
        for i in (0, 100, len(d) - max(H) - 1):
            assert np.isclose(
                d[str(h)].iat[i], 10000 * np.linalg.norm(r.iloc[i + 1 : i + h + 1])
            )
    d = d.iloc[: -max(H)].copy()
    assert np.isfinite(d[hybrid + list(map(str, H))]).all().all()
    return d


def summarize(frame, period, h, regime):
    # Resample days separately within each month while pairing every model.
    x = frame[["A", "B", "C", "D"]].values
    days, indices = np.unique(frame.time.dt.strftime("%Y-%m-%d"), return_inverse=True)
    rng = np.random.default_rng(cfg["seed"])
    w = np.zeros((cfg["resamples"], len(days)))
    for month in sorted(set(i[:7] for i in days)):
        ix = [i for i, v in enumerate(days) if v.startswith(month)]
        w[:, ix] = rng.multinomial(len(ix), np.ones(len(ix)) / len(ix), size=len(w))
    w = np.vstack([np.ones(len(days)), w])
    counts = (w @ np.bincount(indices))[:, None]

    def stats(values):
        sums = np.stack([np.bincount(indices, weights=v) for v in values.T], axis=1)
        return (w @ sums) / counts

    results = []
    for metric, a in [("MAE", stats(abs(x))), ("RMSE", np.sqrt(stats(x * x)))]:
        for j, name in enumerate("ABCD"):
            row = dict(
                period=period,
                h=h,
                regime=regime,
                model=name,
                metric=metric,
                n=len(frame),
            )
            for label, v in [
                ("bp", a[:, j]),
                ("gain_A", 100 * (1 - a[:, j] / a[:, 0])),
                ("gain_C", 100 * (1 - a[:, j] / a[:, 2])),
                ("delta_C", a[:, 2] - a[:, j]),
            ]:
                row[label] = v[0]
                row[label + "_lo"], row[label + "_hi"] = np.quantile(
                    v[1:], [0.025, 0.975]
                )
            results.append(row)
    return results


def run(root):
    data = [load(root, i) for i in range(7, 13)]
    costs = []
    attrs = []
    scores = []
    folds = []
    for h in H:
        fresh = []
        for i in range(2, len(data)):
            train = pd.concat(data[:i], ignore_index=True)
            test = data[i]
            month = i + 7
            assert train.time.max() + pd.Timedelta(minutes=max(H)) < test.time.min()
            cuts = train.volatility_1h.quantile([1 / 3, 2 / 3]).values
            if h == H[0]:
                folds.append(
                    [
                        month,
                        len(train),
                        len(test),
                        train.time.max(),
                        test.time.min(),
                        test.time.max(),
                        *cuts,
                    ]
                )
            errors = test[["time"]].copy()
            errors["regime"] = np.array(["low", "mid", "high"])[
                np.searchsorted(cuts, test.volatility_1h)
            ]
            for name in "ABCD":
                cols = hybrid if name == "D" else base
                X = train[cols].to_numpy()
                Y = train[str(h)].to_numpy()
                T = test[cols].to_numpy()
                start = perf_counter()
                if name == "B":
                    model = make_pipeline(
                        StandardScaler(), Ridge(alpha=cfg["ridge_alpha"])
                    ).fit(X, Y)
                if name in "CD":
                    model = xgb.XGBRegressor(**cfg["xgb"]).fit(X, Y)
                fit = perf_counter() - start if name != "A" else 0
                times = []
                for _ in range(5):
                    start = perf_counter()
                    pred = (
                        10000 * np.sqrt(h) * T[:, 3]
                        if name == "A"
                        else model.predict(T).clip(0)
                    )
                    times.append(perf_counter() - start)
                errors[name] = pred - test[str(h)].to_numpy()
                costs.append(
                    [
                        month,
                        h,
                        name,
                        fit,
                        np.median(times) * 1e6 / len(T),
                        len(model.get_booster().save_raw()) if name in "CD" else 0,
                    ]
                )
                if name in "CD" and month >= 11:
                    sv = model.get_booster().predict(
                        xgb.DMatrix(T[::10]), pred_contribs=True
                    )
                    np.testing.assert_allclose(
                        sv.sum(1), model.predict(T[::10]), atol=0.001, rtol=0.0001
                    )
                    mag = abs(sv[:, :-1]).mean(0)
                    for col, v in zip(cols, mag, strict=True):
                        attrs.append([month, h, name, col, v, 100 * v / mag.sum()])
            scores.extend(summarize(errors, month, h, "all"))
            if month >= 11:
                fresh.append(errors)
            print(month, h, flush=True)
        both = pd.concat(fresh)
        for reg in ["all", "low", "mid", "high"]:
            scores.extend(
                summarize(
                    both if reg == "all" else both[both.regime == reg], "fresh", h, reg
                )
            )
    pd.DataFrame(scores).to_csv(here / "metrics.csv", index=False)
    for filename, header, rows in [
        ("costs", "month h model fit_s batch_us_per_row booster_bytes", costs),
        ("shap", "month h model feature mean_abs_bp share_pct", attrs),
        (
            "folds",
            "month n_train n_test last_train first_test last_test low_cut high_cut",
            folds,
        ),
    ]:
        pd.DataFrame(rows, columns=header.split()).to_csv(
            here / (filename + ".csv"), index=False
        )


if __name__ == "__main__":
    with threadpool_limits(limits=1):
        run(Path(sys.argv[1]))
