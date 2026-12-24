"""Run after replay_month.py. Arguments are July through October CSVs in order."""

import sys

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    precision_recall_fscore_support,
    roc_auc_score,
)
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from pulserisk.detection.online_iforest import FEATURE_NAMES


def prepare(path):
    d = pd.read_csv(path, parse_dates=["time"])
    assert d.time.diff().dropna().eq(pd.Timedelta(minutes=1)).all()
    p = np.log(d.close)
    r = p.diff()
    s = np.sign(d.return_1h)
    for h in (5, 15, 30):
        d[f"Past{h}"] = 1e4 * np.sqrt(r.pow(2).rolling(h).sum())
        scale = d.volatility_1h * np.sqrt(h)
        d[f"V{h}"] = 1e4 * np.sqrt(r.pow(2).rolling(h).sum().shift(-h))
        d[f"R{h}"] = (-s * (p.shift(-h) - p) > 1.5 * scale).astype(int)
        if h > 5:
            d[f"Exc{h}"] = 1e4 * (p - np.log(d.low.rolling(h).min().shift(-h))).clip(
                lower=0
            )
            d[f"L{h}"] = (
                p - np.log(d.low.rolling(h).min().shift(-h)) > 2 * scale
            ).astype(int)
    d["gross"] = s * (d.open.shift(-17) / d.open.shift(-2) - 1)
    assert d.iloc[30:-30].notna().all().all()
    assert d.drop(columns=["Past5", "Past15", "Past30"]).iloc[:-30].notna().all().all()
    return d.iloc[:-30].copy()


def table(header, rows):
    print("| " + " | ".join(header.split()) + " |")
    print("|" + "---|" * len(header.split()))
    for row in rows:
        print("| " + " | ".join(map(str, row)) + " |")
    print()


def evaluate(train, d):
    cuts = train.raw.quantile([0.2, 0.4, 0.6, 0.8, 0.9]).values
    print(
        "Training quintile cuts and strategy P90", ", ".join(f"{x:.5f}" for x in cuts)
    )
    print()
    days = pd.factorize(d.time.dt.date)[0]
    n = days.max() + 1
    weights = np.random.default_rng(42).multinomial(n, np.ones(n) / n, 2000)

    def means(x, mask):
        count = np.bincount(days[mask], minlength=n)
        sums = np.bincount(days[mask], weights=np.asarray(x)[mask], minlength=n)
        return np.r_[sums.sum() / count.sum(), (weights @ sums) / (weights @ count)]

    def ci(x):
        a, b = np.quantile(x[1:], [0.025, 0.975])
        return f"{x[0]:+.4f} [{a:+.4f}, {b:+.4f}]"

    q = np.searchsorted(cuts[:4], d.raw)
    print("Q1–Q5 counts", np.bincount(q).tolist())
    print()
    assoc = []
    reg = []
    cls = []
    diff = []
    allrows = np.ones(len(d), bool)
    for target in "V5 V15 V30 R5 R15 R30 L15 L30".split():
        cont = target.startswith("V")
        y = d[target].to_numpy()
        z = y if cont else y * 100
        assoc.append(
            [
                target,
                *[f"{z[q == j].mean():.3f}" for j in range(5)],
                ci(means(z, q == 4) - means(z, q < 4)),
            ]
        )
        loss = {}
        for name, cols in zip(
            "ABCD",
            [
                ["volatility_1h", "return_1h"],
                list(FEATURE_NAMES),
                [*FEATURE_NAMES, "raw"],
                [*FEATURE_NAMES, "raw", "rank"],
            ],
            strict=True,
        ):
            scaler = StandardScaler()
            X = scaler.fit_transform(train[cols])
            Xt = scaler.transform(d[cols])
            if cont:
                pred = Ridge(alpha=1).fit(X, train[target]).predict(Xt).clip(0)
                loss[name] = abs(y - pred)
                reg.append(
                    [
                        target,
                        name,
                        f"{loss[name].mean():.4f}",
                        f"{np.mean((y - pred) ** 2) ** 0.5:.4f}",
                        f"{100 * (1 - loss[name].mean() / loss['A'].mean()):+.2f}",
                    ]
                )
            else:
                pred = (
                    LogisticRegression(C=1, max_iter=500)
                    .fit(X, train[target])
                    .predict_proba(Xt)[:, 1]
                )
                flag = pred >= train[target].mean()
                metrics = precision_recall_fscore_support(
                    y, flag, average="binary", zero_division=0
                )[:3]
                loss[name] = (y - pred) ** 2
                bins = np.minimum((pred * 10).astype(int), 9)
                ece = abs(np.bincount(bins, weights=y - pred)).sum() / len(y)
                cls.append(
                    [
                        target,
                        name,
                        *[
                            f"{v:.5f}"
                            for v in (
                                *metrics,
                                average_precision_score(y, pred),
                                roc_auc_score(y, pred),
                                loss[name].mean(),
                                ece,
                                y.mean(),
                                pred.mean(),
                            )
                        ],
                        "/".join(map(str, confusion_matrix(y, flag).ravel())),
                    ]
                )
        diff.append(
            [
                target,
                *[
                    ci(means((loss["B"] - loss[k]) * (1 if cont else 10000), allrows))
                    for k in "CD"
                ],
            ]
        )
    table("Target Q1 Q2 Q3 Q4 Q5 Q5−rest", assoc)
    table("Target Model MAE RMSE Gain_vs_A(%)", reg)
    table(
        "Target Model Precision Recall F1 AP ROC Brier ECE Actual Forecast TN/FP/FN/TP",
        cls,
    )
    table("Target B−C B−D", diff)
    extra = []
    for h in (5, 15, 30):
        past = d[f"Past{h}"]
        for label, x in [
            (f"Rise{h}", 100 * (d[f"V{h}"] > past).where(past.notna()).astype(float)),
            (f"Exc{h}", d.get(f"Exc{h}")),
        ]:
            if x is None:
                continue
            valid = x.notna().to_numpy()
            extra.append(
                [
                    label,
                    *[f"{x[q == j].mean():.3f}" for j in range(5)],
                    ci(means(x, valid & (q == 4)) - means(x, valid & (q < 4))),
                ]
            )
    table("Supplement Q1 Q2 Q3 Q4 Q5 Q5−rest", extra)
    trades = d[d.time.dt.minute % 15 == 0]
    rows = []
    eligible = (d.time.dt.minute % 15 == 0) & (d.return_1h != 0)
    skipped = eligible & (d.raw > cuts[4])
    print(
        "Paired filter minus base, bp per opportunity (gross then net)",
        ci(means(-10000 * d.gross * skipped, eligible)),
        ci(means((24 - 10000 * d.gross) * skipped, eligible)),
        "\n",
    )
    print("Training median hourly volatility", train.volatility_1h.median(), "\n")
    for regime, part in [
        ("All", trades),
        ("Low", trades[trades.volatility_1h <= train.volatility_1h.median()]),
        ("High", trades[trades.volatility_1h > train.volatility_1h.median()]),
    ]:
        for name, keep in [
            ("Base", part.return_1h != 0),
            ("Filter", (part.raw <= cuts[4]) & (part.return_1h != 0)),
            ("Cash", part.raw < 0),
        ]:
            pnl = np.where(
                keep.reindex(trades.index, fill_value=False), trades.gross - 0.0024, 0
            )
            equity = np.r_[1, np.cumprod(1 + pnl)]
            active = (part.gross[keep] - 0.0024).to_numpy()
            rows.append(
                [
                    regime,
                    name,
                    len(active),
                    f"{100 * (equity[-1] - 1):.2f}",
                    f"{100 * (equity / np.maximum.accumulate(equity) - 1).min():.2f}",
                    f"{np.sqrt(365 * 96) * pnl.mean() / pnl.std():.2f}"
                    if pnl.std()
                    else "—",
                    f"{100 * (active > 0).mean():.2f}" if len(active) else "—",
                    f"{100 * active[active <= np.quantile(active, 0.05)].mean():.3f}"
                    if len(active)
                    else "—",
                ]
            )
    table("Regime Rule N Net% DD% Sharpe Win% ES5%", rows)


if __name__ == "__main__":
    a, b, c, d = map(prepare, sys.argv[1:])
    assert [x.time.iloc[0].month for x in (a, b, c, d)] == [7, 8, 9, 10]
    with threadpool_limits(1):
        for title, test in [("September validation", c), ("October test", d)]:
            print("###", title, "\n")
            print(
                "Training rows",
                len(a) + len(b),
                "• Evaluation rows",
                len(test),
                "• UTC",
                test.time.iloc[0],
                "through",
                test.time.iloc[-1],
                "\n",
            )
            evaluate(pd.concat([a, b]), test)
