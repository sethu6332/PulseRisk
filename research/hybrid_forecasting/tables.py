"""Render benchmark tables as Markdown."""

from pathlib import Path

import pandas as pd

root = Path(__file__).resolve().parent
m = pd.read_csv(root / "metrics.csv")


def table(head, rows):
    print("| " + " | ".join(head.split()) + " |")
    print("|" + "---|" * len(head.split()))
    for row in rows:
        print("| " + " | ".join(map(str, row)) + " |")
    print()


def ci(r, k):
    return f"{r[k]:.3f} [{r[k + '_lo']:.3f}, {r[k + '_hi']:.3f}]"


print("## Fresh holdouts pooled\n")
rows = []
for (h, name), x in m[(m.period == "fresh") & (m.regime == "all")].groupby(
    ["h", "model"]
):
    a, b = x.set_index("metric").loc["MAE"], x.set_index("metric").loc["RMSE"]
    rows.append([h, name, ci(a, "bp"), ci(b, "bp"), ci(a, "gain_A"), ci(b, "gain_A")])
table("Minutes Model MAE RMSE MAE_gain_vs_A% RMSE_gain_vs_A%", rows)
print("## Walk-forward results and volatility regimes\n")
for metric in ("MAE", "RMSE"):
    print("###", metric, "\n")
    rows = []
    for (p, r, h), x in m[m.metric == metric].groupby(
        ["period", "regime", "h"], sort=False
    ):
        z = x.set_index("model")
        rows.append(
            [
                p,
                r,
                h,
                *[f"{z.loc[n, 'bp']:.3f}" for n in "ABCD"],
                ci(z.loc["D"], "gain_C"),
            ]
        )
    table("Month Regime Minutes A B C D D_gain_vs_C%", rows)
print("## Compute and attribution\n")
c = pd.read_csv(root / "costs.csv")
table(
    "Minutes Model Fit_seconds Batch_µs/row Booster_KiB",
    [
        [
            h,
            n,
            f"{x.fit_s.median():.4f}",
            f"{x.batch_us_per_row.median():.4f}",
            round(x.booster_bytes.median() / 1024, 1) if n in "CD" else "—",
        ]
        for (h, n), x in c[c.month >= 11].groupby(["h", "model"])
    ],
)
s = pd.read_csv(root / "shap.csv")
table(
    "Feature D_5m% D_15m% D_30m%",
    [
        [n, *[f"{v:.2f}" for v in x.groupby("h").share_pct.mean()]]
        for n, x in s[s.model == "D"].groupby("feature")
    ],
)
