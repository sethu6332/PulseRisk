import sys
from pathlib import Path

import numpy as np
import pandas as pd
from config import OUT, H
from data import features, load
from metrics import classify, explain, measure
from models import SPECS, direction, empirical, hazard
from threadpoolctl import threadpool_limits


def run(root, final):
    data = []
    classification = []
    results = []
    counts = []
    sensitivity = []
    explanations = []
    predictions = []
    if final:
        val = pd.read_csv(OUT / "validation.csv")
        chosen = (
            val[val.model.isin(["strength", "linear", "tree", "eight", "momentum"])]
            .groupby("model")
            .brier.mean()
            .idxmin()
        )
        print("locked", chosen)
    for m in range(7, 13 if final else 11):
        raw, x = load(root, m)
        data.append(x)
        trend = x[x.side != 0]
        ep = trend.groupby("episode").tail(1)
        dur = ep.loc[ep.event, "age"] + 1
        counts.append(
            [
                m,
                len(raw),
                len(x),
                *(x.side.eq(i).sum() for i in [1, -1, 0]),
                len(ep),
                len(dur),
                *dur.quantile([0.1, 0.25, 0.5, 0.75, 0.9, 0.99]),
                dur.max(),
                (trend.follow >= 60).sum(),
            ]
        )
        for entry in [1.0, 1.25, 1.5]:
            alt = features(raw, entry).loc[x.index]
            sensitivity.append(
                [
                    m,
                    entry,
                    (alt.side != 0).mean(),
                    ((alt.side != 0) & (alt.age == 0)).sum(),
                ]
            )
        if m not in ([11, 12] if final else [9, 10]):
            continue
        train = pd.concat(data[:-1], ignore_index=True)
        assert train.time.max() < x.time.min() and set(train.episode).isdisjoint(
            x.episode
        )
        for name, p in direction(train, x):
            classification.extend(
                classify(x, p, name, m, train.log_return_1m.abs().median())
            )
        train = train[train.side != 0]
        test = trend[trend.follow >= 60].copy()
        test["vol"] = np.searchsorted(
            train.volatility_1h.quantile([1 / 3, 2 / 3]), test.volatility_1h
        )
        test["age_group"] = np.searchsorted([4, 14, 29], test.age)
        assert (test.event | (test.remaining >= 60)).all()
        u, c = empirical(train, test)
        curves = {"duration": u, "ageKM": c}
        for name in SPECS:
            pred, mods = hazard(train, test, name)
            curves[name] = pred
            if final and name == chosen:
                explanations.extend(explain(test, mods, name, m))
        for name, p in curves.items():
            assert ((p >= 0) & (p <= 1)).all() and (np.diff(p, axis=1) <= 0).all()
            results.extend(measure(test, p, name, m))
        print(m, len(test), flush=True)
        if final:
            for name, p in curves.items():
                for j, h in enumerate(H):
                    test[f"{name}_{h}"] = p[:, j]
            predictions.append(test)
    prefix = "test" if final else "validation"
    pd.DataFrame(results).to_csv(OUT / f"{prefix}.csv", index=False)
    pd.DataFrame(classification).to_csv(OUT / f"{prefix}_direction.csv", index=False)
    pd.DataFrame(
        counts,
        columns=(
            "month replay usable up down neutral episodes events "
            "p10 p25 median p75 p90 p99 max evaluated"
        ).split(),
    ).to_csv(OUT / "coverage.csv", index=False)
    pd.DataFrame(sensitivity, columns="month entry share starts".split()).to_csv(
        OUT / "sensitivity.csv", index=False
    )
    if final:
        pd.DataFrame(explanations).to_csv(OUT / "attribution.csv", index=False)
        from analysis import analyze

        analyze(pd.concat(predictions, ignore_index=True), chosen)


if __name__ == "__main__":
    with threadpool_limits(1):
        run(Path(sys.argv[1]), sys.argv[2] == "test")
