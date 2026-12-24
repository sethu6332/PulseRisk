"""Fit only the selected logistic hazards using the original monthly replay."""

import argparse
import hashlib
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from pulserisk.trends.model import COLUMNS, DEFAULT, Artifact, Hazard


def train(root):
    sys.path.insert(
        0, str(Path(__file__).resolve().parents[1] / "research/trend_intelligence")
    )
    from config import TREND
    from data import load

    if tuple(TREND) != COLUMNS:
        raise ValueError("Research feature mismatch")
    data = pd.concat([load(root, m)[1] for m in range(7, 12)], ignore_index=True)
    rows = data[data.side != 0]
    hazards = []
    for lo, hi in ((0, 5), (5, 15)):
        fail = rows.event & (rows.remaining <= hi)
        use = ((rows.remaining > lo) | (~rows.event & (rows.remaining == lo))) & (
            rows.follow >= hi
        )
        scaler = StandardScaler()
        X = scaler.fit_transform(rows.loc[use, TREND])
        clf = LogisticRegression(C=0.5, max_iter=500).fit(X, fail[use].astype(int))
        hazards.append(
            Hazard(
                horizon=hi,
                mean=scaler.mean_.tolist(),
                scale=scaler.scale_.tolist(),
                coefficients=clf.coef_[0].tolist(),
                intercept=clf.intercept_[0],
                samples=len(X),
            )
        )
    digest = hashlib.sha256(
        "".join(h.model_dump_json() for h in hazards).encode()
    ).hexdigest()[:12]
    return Artifact(
        version=f"btc-logit-v1-{digest}",
        created_at=datetime.now(UTC),
        trained_through=data.time.max(),
        columns=COLUMNS,
        hazards=hazards,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("replays", type=Path)
    parser.add_argument("--output", type=Path, default=DEFAULT)
    args = parser.parse_args()
    with threadpool_limits(1):
        model = train(args.replays)
    tmp = args.output.with_suffix(".tmp")
    tmp.write_text(model.model_dump_json(indent=2) + "\n")
    tmp.replace(args.output)
    print(args.output, model.version)
