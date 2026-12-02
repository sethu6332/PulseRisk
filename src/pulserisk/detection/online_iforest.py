from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from pysad.models import OnlineIsolationForest

from pulserisk.features.market_features import MarketFeatures

FEATURE_NAMES = (
    "log_return_1m",
    "volatility_5m",
    "volatility_15m",
    "volatility_1h",
    "return_1h",
    "relative_volume_1m",
    "volume_imbalance_1m",
    "trade_count_ratio",
)


@dataclass(frozen=True)
class AnomalyResult:
    score: float | None
    is_warmup: bool
    samples_seen: int


class OnlineMarketDetector:
    """Incremental market anomaly detector."""

    def __init__(
        self,
        num_trees: int = 100,
        max_leaf_samples: int = 32,
        window_size: int = 2048,
        warmup_samples: int = 60,
        random_state: int = 42,
    ) -> None:
        if warmup_samples < 0:
            raise ValueError("Warmup cannot be negative.")

        if window_size < 1 or num_trees < 1:
            raise ValueError("Invalid model configuration.")

        self.model = OnlineIsolationForest(
            num_trees=num_trees,
            max_leaf_samples=max_leaf_samples,
            window_size=window_size,
            random_state=random_state,
        )

        self.warmup_samples = warmup_samples
        self.window_size = window_size
        self.samples_seen = 0

    @staticmethod
    def prepare_features(features: MarketFeatures) -> np.ndarray:
        """Convert MarketFeatures into a numerical vector."""

        vector = np.asarray(
            [getattr(features, name) for name in FEATURE_NAMES],
            dtype=np.float64,
        )

        if vector.shape != (len(FEATURE_NAMES),):
            raise ValueError("Invalid feature vector shape.")

        if not np.isfinite(vector).all():
            raise ValueError("Features contain non-finite values.")

        return vector

    def bootstrap(self, history: Sequence[MarketFeatures]) -> int:
        """Train the detector on historical observations without scoring."""

        if self.samples_seen:
            raise RuntimeError("Detector has already been initialized.")

        for features in history:
            vector = self.prepare_features(features)
            self.model.fit_partial(vector)
            self.samples_seen += 1

        return self.samples_seen

    def process(self, features: MarketFeatures) -> AnomalyResult:
        """Score before learning, after the warmup period."""

        vector = self.prepare_features(features)

        if self.samples_seen < self.warmup_samples:
            self.model.fit_partial(vector)
            self.samples_seen += 1

            return AnomalyResult(
                score=None,
                is_warmup=True,
                samples_seen=self.samples_seen,
            )

        score = self.model.fit_score_partial(vector)
        self.samples_seen += 1

        return AnomalyResult(
            score=float(score),
            is_warmup=False,
            samples_seen=self.samples_seen,
        )
