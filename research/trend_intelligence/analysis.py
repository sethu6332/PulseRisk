import numpy as np
import pandas as pd
from config import OUT, H
from metrics import measure
from models import SPECS


def bounds(curve, q):
    crossed = curve <= 1 - q
    return np.where(crossed.any(axis=1), H[crossed.argmax(axis=1)], np.nan)


def analyze(d, selected):
    names = ["duration", "ageKM", *SPECS]
    curves = {k: d[[f"{k}_{h}" for h in H]].to_numpy() for k in names}
    y = (d.remaining.to_numpy()[:, None] > H) | (
        ~d.event.to_numpy()[:, None] & (d.remaining.to_numpy()[:, None] == H)
    )
    errors = {k: (v - y) ** 2 for k, v in curves.items()}
    rng = np.random.default_rng(77)
    day = d.time.dt.floor("D")
    ids, ix = np.unique(day, return_inverse=True)
    w = np.zeros((4000, len(ids)))
    for m in [11, 12]:
        sel = np.where(pd.DatetimeIndex(ids).month == m)[0]
        w[:, sel] = rng.multinomial(
            len(sel), np.full(len(sel), 1 / len(sel)), size=len(w)
        )
    counts = w @ np.bincount(ix)
    out = []
    groups = []
    duration = []
    bins = []
    for k, v in curves.items():
        for rec in measure(d, v, k, "pooled"):
            j = list(H).index(rec["h"])
            for key, a in [
                ("score", errors[k]),
                ("vsAge", errors["ageKM"] - errors[k]),
                ("vsSelected", errors[selected] - errors[k]),
            ]:
                vals = a[:, j]
                samples = (w @ np.bincount(ix, weights=vals)) / counts
                rec[key] = vals.mean()
                rec[key + "_lo"], rec[key + "_hi"] = np.quantile(
                    samples, [0.025, 0.975]
                )
            out.append(rec)
        for group in ["side", "age_group", "vol"]:
            for value, g in d.groupby(group):
                for rec in measure(g, v[g.index], k, "pooled"):
                    groups.append(dict(**rec, group=group, value=value))
        # Concordance for distinct episode pairs with different truncated durations.
        i, other = rng.integers(len(d), size=(2, 150000))
        t = np.minimum(d.remaining.to_numpy(), 61)
        ok = (t[i] != t[other]) & (
            d.episode.to_numpy()[i] != d.episode.to_numpy()[other]
        )
        expected = np.sum(
            np.diff(np.r_[0, H])
            * (v + np.column_stack([np.ones(len(v)), v[:, :-1]]))
            / 2,
            axis=1,
        )
        sign = np.sign((t[i] - t[other]) * (expected[i] - expected[other]))[ok]
        duration.append(
            dict(
                model=k,
                concordance=(sign > 0).mean() + 0.5 * (sign == 0).mean(),
                grid_ibs=np.trapezoid(
                    np.column_stack([np.zeros(len(v)), errors[k]]),
                    x=np.r_[0, H],
                    axis=1,
                ).mean()
                / 60,
                **{
                    f"q{q}_missing": np.isnan(bounds(v, q / 100)).mean()
                    for q in [10, 50, 90]
                },
            )
        )
        for j, h in enumerate(H):
            for b in range(10):
                mask = np.minimum((v[:, j] * 10).astype(int), 9) == b
                if mask.any():
                    bins.append(
                        [k, h, b, mask.sum(), v[mask, j].mean(), y[mask, j].mean()]
                    )
    pd.DataFrame(out).to_csv(OUT / "pooled.csv", index=False)
    pd.DataFrame(groups).to_csv(OUT / "groups.csv", index=False)
    pd.DataFrame(duration).to_csv(OUT / "duration.csv", index=False)
    pd.DataFrame(bins, columns="model h bin n predicted observed".split()).to_csv(
        OUT / "calibration.csv", index=False
    )
    p = curves[selected]
    sample = d[["time", "side", "age", "strength", "episode"]].copy()
    for j, h in enumerate(H):
        sample[str(h)] = p[:, j]
    for q in [10, 50, 90]:
        sample[f"q{q}_upper"] = bounds(p, q / 100)
    sample.tail(1).to_csv(OUT / "example.csv", index=False)
    for k in [selected, "ageKM", "momentum"]:
        s = curves[k][:, 0]
        warn = s < 0.5
        print(
            k,
            "warnings",
            warn.sum(),
            "precision",
            np.mean(~y[warn, 0]) if warn.any() else None,
            "recall",
            warn[~y[:, 0]].mean(),
        )
    start = d.age.eq(0)
    rows = []
    for name, v in curves.items():
        rows.extend(measure(d[start], v[start], name, "entry"))
    pd.DataFrame(rows).to_csv(OUT / "entry.csv", index=False)
