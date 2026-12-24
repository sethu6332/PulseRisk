"""Shared causal features and portable scoring for the two endpoint classifiers."""

import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import numpy as np

from pulserisk.detection.online_iforest import FEATURE_NAMES
from pulserisk.trends.engine import LABELS

NAMES = tuple(LABELS[i] for i in (-1, 0, 1))
PATH = Path(__file__).with_name("direction.json")
BINS = (2, 5, 10, 15, 20, 25, 30, 35, 45, 60, 90, 120)
COLUMNS = (
    *FEATURE_NAMES,
    "down",
    "neutral",
    "up",
    "age",
    "strength",
    "z",
    "exit_margin",
    "up_margin",
    "down_margin",
    "switches",
    "candidate",
    "confirmation",
    "relative_volume_change",
    "rsi14",
    "return5",
    "return15",
    "normalized5",
    "normalized15",
    "ema8_slope",
    "ema8_gap",
    "ema21_slope",
    "ema21_gap",
)


def matrix(base, prices, side, age, z, switches, goal, run, old_volume):
    """Each row sees just 31 log closes ending at the decision and trailing features."""
    sigma = np.maximum(base[:, 3], 1e-10)
    delta = np.diff(prices[:, -15:], axis=1)
    total = np.abs(delta).sum(axis=1)
    rsi = np.divide(
        delta.clip(min=0).sum(axis=1),
        total,
        out=np.full(len(base), 0.5),
        where=total > 0,
    )

    def ema(span):
        alpha = 2 / (span + 1)
        weights = alpha * (1 - alpha) ** np.arange(29, -1, -1)
        weights[0] = (1 - alpha) ** 29
        prior = prices[:, :-1] @ weights
        diff = prices[:, -1] - prior
        return alpha * diff / sigma, (1 - alpha) * diff / sigma

    r5 = prices[:, -1] - prices[:, -6]
    r15 = prices[:, -1] - prices[:, -16]
    return np.column_stack(
        (
            base,
            side == -1,
            side == 0,
            side == 1,
            age,
            z * side,
            z,
            z * side - 0.35,
            1.25 - z,
            z + 1.25,
            switches,
            goal,
            np.minimum(run, 3),
            base[:, 5] - old_volume,
            100 * rsi,
            r5,
            r15,
            r5 / (np.sqrt(5) * sigma),
            r15 / (np.sqrt(15) * sigma),
            *ema(8),
            *ema(21),
        )
    )


def bucket(x):
    return x[:, 8:11].argmax(1) * (len(BINS) + 1) + np.searchsorted(
        BINS, x[:, 11], side="right"
    )


def softmax(logits):
    a = np.exp(logits - logits.max(axis=1, keepdims=True))
    return a / a.sum(axis=1, keepdims=True)


def probabilities(spec, x):
    if spec["kind"] == "transition":
        scores = np.log(np.asarray(spec["table"])[bucket(x)])
    elif spec["kind"] == "logistic":
        scores = (x - spec["mean"]) / spec["scale"] @ np.asarray(spec["coef"]).T + spec[
            "bias"
        ]
    else:
        # XGBoost numerical splits only. Multiclass boosting cycles over the classes.
        values = x.astype(np.float32)
        scores = np.zeros((len(x), 3), dtype=np.float32)
        for j, tree in enumerate(spec["trees"]):
            left, right, feature, threshold = tree
            nodes = np.zeros(len(x), dtype=int)
            for _ in range(spec["depth"]):
                split = left[nodes] >= 0
                if not split.any():
                    break
                go_left = values[np.arange(len(x)), feature[nodes]] < threshold[nodes]
                nodes = np.where(
                    split, np.where(go_left, left[nodes], right[nodes]), nodes
                )
            scores[:, j % 3] += threshold[nodes]
    return softmax(scores.astype(float) / spec["temperature"])


def prepare(spec):
    if spec["kind"] == "xgboost":
        spec["trees"] = [
            [
                np.array(v, dtype=np.float32 if i == 3 else int)
                for i, v in enumerate(tree)
            ]
            for tree in spec["trees"]
        ]
    return spec


@lru_cache(maxsize=1)
def load_direction():
    artifact = json.loads(PATH.read_text())
    if (
        tuple(artifact["columns"]) != COLUMNS
        or tuple(artifact["classes"]) != NAMES
        or set(artifact["models"]) != {"5", "15"}
    ):
        raise ValueError("Direction schema mismatch")
    artifact["cutoff"] = datetime.fromisoformat(artifact["cutoff"])
    for spec in artifact["models"].values():
        prepare(spec)
    return artifact
