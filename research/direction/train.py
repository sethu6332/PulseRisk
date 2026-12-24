"""Train locked walk-forward direction forecasts on the PulseRisk replay files."""

import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import balanced_accuracy_score, confusion_matrix, f1_score
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits
from xgboost import XGBClassifier

from pulserisk.trends.direction import (
    BINS,
    COLUMNS,
    FEATURE_NAMES,
    NAMES,
    PATH,
    bucket,
    matrix,
    prepare,
    probabilities,
    softmax,
)
from pulserisk.trends.engine import transition

OUT = Path(__file__).resolve().parent
H = (5, 15)


def segment(d):
    if len(d) < 76:
        return None
    p = np.log(d.close.to_numpy())
    base = d[list(FEATURE_NAMES)].to_numpy()
    z = np.zeros(len(p))
    z[30:] = (p[30:] - p[:-30]) / (np.sqrt(30) * np.maximum(base[30:, 3], 1e-10))
    prev = None
    states = []
    for val in z:
        side, goal, run = transition(val, prev)
        prev = SimpleNamespace(side=side, goal=goal, run=run)
        states.append((side, goal, run))
    s, g, r = np.array(states).T
    starts = np.r_[True, s[1:] != s[:-1]]
    idx = np.arange(len(d))
    age = idx - np.maximum.accumulate(np.where(starts, idx, 0))
    switches = np.convolve(starts, np.ones(60), "valid")
    resets = np.flatnonzero((s == 0) & (idx >= 60))
    if not len(resets):
        return None
    i = resets[0]
    x = matrix(
        base[i:],
        np.lib.stride_tricks.sliding_window_view(p, 31)[i - 30 :],
        s[i:],
        age[i:],
        z[i:],
        switches[i - 59 :],
        g[i:],
        r[i:],
        base[i - 5 : -5, 5],
    )
    frame = pd.DataFrame(x, columns=COLUMNS)
    frame["time"] = d.time.to_numpy()[i:]
    frame["current"] = s[i:] + 1
    for h in H:
        frame[str(h)] = frame.current.shift(-h)
    return frame


def month(root, m):
    d = pd.read_csv(root / f"pr{m:02}.csv", parse_dates=["time"])
    if not d.time.is_monotonic_increasing or d.time.duplicated().any():
        raise ValueError("Timestamp order")
    if (
        not (d.time - pd.Timedelta(minutes=1))
        .dt.strftime("%Y-%m")
        .eq(f"2026-{m:02}")
        .all()
    ):
        raise ValueError("Wrong month")
    parts = [
        segment(g)
        for _, g in d.groupby(d.time.diff().ne(pd.Timedelta(minutes=1)).cumsum())
    ]
    df = pd.concat(parts, ignore_index=True)
    assert np.isfinite(df[list(COLUMNS)]).all().all()
    print(m, len(df), df.current.value_counts().sort_index().tolist(), flush=True)
    return df


def losses(y, p):
    return -np.log(p[np.arange(len(y)), y].clip(1e-15)), ((p - np.eye(3)[y]) ** 2).sum(
        axis=1
    )


def metrics(y, p):
    logs, b = losses(y, p)
    pred = p.argmax(1)

    def ece(actual, forecast):
        return abs(
            np.bincount(
                np.minimum((forecast * 10).astype(int), 9),
                weights=actual.astype(float) - forecast,
            )
        ).sum() / len(y)

    return dict(
        n=len(y),
        logloss=logs.mean(),
        brier=b.mean(),
        accuracy=(y == pred).mean(),
        macro_f1=f1_score(y, pred, average="macro", labels=[0, 1, 2], zero_division=0),
        balanced=balanced_accuracy_score(y, pred),
        ece=ece(pred == y, p.max(1)),
        class_ece=[ece(y == i, p[:, i]) for i in range(3)],
        matrix=confusion_matrix(y, pred, labels=[0, 1, 2]).tolist(),
    )


def fit(fitset, cal, test, h):
    x, xc, xt = [a[list(COLUMNS)].to_numpy(dtype=float) for a in [fitset, cal, test]]
    y, yc = [a[str(h)].to_numpy(dtype=int) for a in [fitset, cal]]
    results = {"persistence": np.eye(3)[test.current]}
    specs = {}
    for name in ["transition", "logistic", "xgboost"]:
        spec = dict(kind=name)
        if name == "transition":
            counts = np.ones((3 * (len(BINS) + 1), 3))
            np.add.at(counts, (bucket(x), y), 1)
            table = counts / counts.sum(1, keepdims=True)
            spec["table"] = table.tolist()
            a, b = np.log(table[bucket(xc)]), np.log(table[bucket(xt)])
        elif name == "logistic":
            scaler = StandardScaler().fit(x)
            model = LogisticRegression(C=0.5, max_iter=600).fit(scaler.transform(x), y)
            a, b = [model.decision_function(scaler.transform(v)) for v in (xc, xt)]
            spec.update(
                mean=scaler.mean_.tolist(),
                scale=scaler.scale_.tolist(),
                coef=model.coef_.tolist(),
                bias=model.intercept_.tolist(),
            )
        else:
            model = XGBClassifier(
                n_estimators=100,
                max_depth=4,
                learning_rate=0.08,
                min_child_weight=25,
                reg_lambda=5,
                base_score=0.5,
                random_state=42,
                tree_method="hist",
                n_jobs=1,
            ).fit(x, y)
            a, b = [model.predict(v, output_margin=True) for v in (xc, xt)]
            trees = json.loads(model.get_booster().save_raw(raw_format="json"))[
                "learner"
            ]["gradient_booster"]["model"]["trees"]
            spec.update(
                depth=4,
                trees=[
                    [
                        t[key]
                        for key in (
                            "left_children",
                            "right_children",
                            "split_indices",
                            "split_conditions",
                        )
                    ]
                    for t in trees
                ],
            )
        temp = minimize_scalar(
            lambda t, logits=a: losses(yc, softmax(logits.astype(float) / t))[0].mean(),
            bounds=(0.45, 2.5),
            method="bounded",
        ).x
        spec["temperature"] = float(temp)
        results[name] = softmax(b.astype(float) / temp)
        specs[name] = spec
        np.testing.assert_allclose(
            probabilities(prepare(json.loads(json.dumps(spec))), xt[:512]),
            results[name][:512],
            atol=3e-6,
        )
    return results, specs


def run(root):
    data = [month(root, m) for m in (7, 8)]
    rows = []
    models = {}
    examples = []
    splits = []
    for m in range(9, 13):
        if m == 12:
            val = pd.DataFrame(rows)
            val = val[(val.group == "all") & (val.model != "persistence")]
            choice = {
                h: val[val.h == h].groupby("model").logloss.mean().idxmin() for h in H
            }
            for h, name in choice.items():
                scores = val[(val.h == h) & (val.model == name)]
                if (scores.log_gain_lo <= 0).any() or (scores.brier_gain_lo <= 0).any():
                    choice[h] = "transition"
            print("LOCKED", choice, flush=True)
        current = month(root, m)
        for h in H:
            prev = pd.concat(data, ignore_index=True).dropna(subset=[str(h)])
            test = current.dropna(subset=[str(h)])
            boundary = prev.time.max().floor("D") - pd.Timedelta(days=6)
            gap = pd.Timedelta(minutes=h)
            fitset = prev[prev.time + gap < boundary]
            cal = prev[prev.time >= boundary]
            assert (
                fitset.time.max() + gap < cal.time.min()
                and cal.time.max() + gap < test.time.min()
            )
            splits.append(
                [
                    m,
                    h,
                    len(fitset),
                    len(cal),
                    len(test),
                    fitset.time.max(),
                    cal.time.min(),
                    cal.time.max(),
                    test.time.min(),
                    test.time.max(),
                ]
            )
            results, specs = fit(fitset, cal, test, h)
            now = test.current.to_numpy()
            y = test[str(h)].to_numpy(dtype=int)
            ref = losses(y, results["transition"])
            day = pd.factorize(test.time.dt.floor("D"))[0]
            n = day.max() + 1
            weights = np.random.default_rng(42).multinomial(n, np.full(n, 1 / n), 3000)
            for name, p in results.items():
                for group, mask in [
                    ("all", now >= 0),
                    ("changed", now != y),
                    ("unchanged", now == y),
                    *[(k, now == i) for i, k in enumerate(NAMES)],
                ]:
                    rec = dict(
                        month=m,
                        h=h,
                        model=name,
                        group=group,
                        **metrics(y[mask], p[mask]),
                    )
                    if group == "all":
                        for key, a, b in zip(
                            ["log", "brier"], ref, losses(y, p), strict=True
                        ):
                            v = (
                                weights
                                @ np.bincount(day, weights=a - b)
                                / (weights @ np.bincount(day))
                            )
                            rec[key + "_gain_lo"], rec[key + "_gain_hi"] = np.quantile(
                                v, [0.025, 0.975]
                            )
                        guess = p.argmax(1)
                        rec["switch_precision"] = (
                            float((guess[guess != now] == y[guess != now]).mean())
                            if (guess != now).any()
                            else None
                        )
                    rows.append(rec)
            print(
                m,
                h,
                [(k, round(losses(y, v)[0].mean(), 4)) for k, v in results.items()],
                flush=True,
            )
            if m == 12:
                pick = choice[h]
                models[str(h)] = specs[pick]
                for i in [0, 90, 180, 360]:
                    examples.append(
                        [
                            test.time.iloc[i],
                            h,
                            NAMES[now[i]],
                            *results[pick][i],
                            NAMES[y[i]],
                        ]
                    )
        data.append(current)
    artifact = dict(
        columns=COLUMNS,
        classes=NAMES,
        cutoff="2026-12-01T00:00:00+00:00",
        models=models,
    )
    artifact["version"] = (
        "direction-v1-" + hashlib.sha256(json.dumps(artifact).encode()).hexdigest()[:12]
    )
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(artifact, separators=(",", ":"), allow_nan=False) + "\n")
    tmp.replace(PATH)
    pd.DataFrame(rows).to_csv(OUT / "metrics.csv", index=False)
    pd.DataFrame(
        splits,
        columns=(
            "month h train calibration test fit_end cal_start "
            "cal_end test_start test_end"
        ).split(),
    ).to_csv(OUT / "splits.csv", index=False)
    pd.DataFrame(
        examples, columns="time h current down sideways up outcome".split()
    ).to_csv(OUT / "examples.csv", index=False)


if __name__ == "__main__":
    with threadpool_limits(1):
        run(Path(sys.argv[1]))
