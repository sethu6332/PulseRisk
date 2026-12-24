"""Portable, non-executable artifact for the two validated logistic hazards."""

import json
import os
from datetime import datetime
from functools import lru_cache
from math import exp, fsum, isfinite
from pathlib import Path

from pydantic import AwareDatetime, BaseModel, FiniteFloat, model_validator

from pulserisk.detection.online_iforest import FEATURE_NAMES

DEFAULT = Path(__file__).with_name("btc_hazard.json")
COLUMNS = (
    *FEATURE_NAMES,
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
)


class Hazard(BaseModel):
    horizon: int
    mean: list[FiniteFloat]
    scale: list[FiniteFloat]
    coefficients: list[FiniteFloat]
    intercept: FiniteFloat
    samples: int

    def continuation(self, x):
        logit = self.intercept + fsum(
            (value - m) / s * w
            for value, m, s, w in zip(
                x, self.mean, self.scale, self.coefficients, strict=True
            )
        )
        if not isfinite(logit):
            raise ValueError("Nonfinite hazard")
        return 1 / (1 + exp(min(700, logit)))


class Artifact(BaseModel):
    version: str
    trained_through: AwareDatetime
    created_at: AwareDatetime
    columns: tuple[str, ...]
    hazards: list[Hazard]

    @model_validator(mode="after")
    def valid(self):
        if self.columns != COLUMNS or [h.horizon for h in self.hazards] != [5, 15]:
            raise ValueError("Incompatible hazard model")
        for h in self.hazards:
            if (
                any(len(v) != len(COLUMNS) for v in (h.mean, h.scale, h.coefficients))
                or min(h.scale) <= 0
            ):
                raise ValueError("Incompatible feature scaling")
        return self

    def predict(self, at: datetime, features):
        if at <= self.trained_through:
            raise ValueError("Training overlap")
        x = [features[c] for c in COLUMNS]
        a, b = self.hazards
        p = a.continuation(x)
        return p, p * b.continuation(x)


@lru_cache(maxsize=1)
def load_model():
    path = Path(os.getenv("PULSERISK_TREND_MODEL", DEFAULT))
    return Artifact.model_validate(json.loads(path.read_text()))


if __name__ == "__main__":
    model = load_model()
    print(model.version, model.trained_through, [h.samples for h in model.hazards])
