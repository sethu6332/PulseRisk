from pathlib import Path

import numpy as np

from pulserisk.detection.online_iforest import FEATURE_NAMES

OUT = Path(__file__).resolve().parent
H = np.array([5, 15, 30, 60])
BASE = list(FEATURE_NAMES)
DIRECTION = BASE + ["m5", "m15", "slope", "spread"]
TREND = BASE + [
    "side",
    "age",
    "strength",
    "aligned5",
    "aligned15",
    "aligned_slope",
    "aligned_spread",
    "drawback",
    "switches",
    "weak",
]
TREE = dict(
    max_depth=3,
    n_estimators=90,
    learning_rate=0.08,
    min_child_weight=30,
    reg_lambda=5,
    n_jobs=1,
    random_state=42,
)
