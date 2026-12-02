from collections.abc import Iterable
from dataclasses import dataclass
from math import isfinite

from pysad.transform.probability_calibration import (
    ConformalProbabilityCalibrator,
)


@dataclass(frozen=True)
class CalibrationResult:
    raw_score: float
    calibrated_score: float
    calibration_samples: int
    is_ready: bool
    is_anomaly: bool


class OnlineScoreCalibrator:
    """Calibrate anomaly scores against a rolling historical baseline."""

    def __init__(
        self,
        window_size: int = 1000,
        min_calibration_samples: int = 200,
        alert_threshold: float = 0.99,
    ) -> None:
        if window_size < 1:
            raise ValueError("Window size must be positive.")

        if not 1 <= min_calibration_samples <= window_size:
            raise ValueError("Invalid minimum calibration sample count.")

        if not 0.0 < alert_threshold <= 1.0:
            raise ValueError("Alert threshold must be in (0, 1].")

        self.window_size = window_size
        self.min_calibration_samples = min_calibration_samples
        self.alert_threshold = alert_threshold

        self.calibrator = ConformalProbabilityCalibrator(window_size=window_size)
        self.samples_seen = 0

    @staticmethod
    def _validate_score(score: float) -> float:
        score = float(score)

        if not isfinite(score):
            raise ValueError("Anomaly score must be finite.")

        return score

    def fit(self, historical_scores: Iterable[float]) -> int:
        """Seed calibration with historical raw anomaly scores."""

        for raw_score in historical_scores:
            score = self._validate_score(raw_score)
            self.calibrator.fit_partial(score)
            self.samples_seen += 1

        return self.samples_seen

    def process(self, raw_score: float) -> CalibrationResult:
        """Calibrate one new score and determine whether to alert."""

        score = self._validate_score(raw_score)

        # Require a sufficiently large baseline before enabling alerts.
        is_ready = self.samples_seen >= self.min_calibration_samples

        calibrated = self.calibrator.fit_transform_partial(score)
        self.samples_seen += 1

        return CalibrationResult(
            raw_score=score,
            calibrated_score=float(calibrated),
            calibration_samples=min(self.samples_seen, self.window_size),
            is_ready=is_ready,
            is_anomaly=is_ready and calibrated >= self.alert_threshold,
        )
