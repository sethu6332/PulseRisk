"""Evaluation of the existing rolling conformal score calibrator."""

from __future__ import annotations

from math import isfinite
from statistics import fmean

from pulserisk.detection.calibration import OnlineScoreCalibrator


def _summary(values: list[float]) -> dict | None:
    if not values:
        return None
    ordered = sorted(values)
    return {
        "count": len(values),
        "mean": fmean(values),
        "min": ordered[0],
        "p50": ordered[len(ordered) // 2],
        "p90": ordered[min(int((len(ordered) - 1) * 0.90), len(ordered) - 1)],
        "max": ordered[-1],
    }


def evaluate_calibration_sensitivity(
    raw_scores: list[float],
    *,
    thresholds: tuple[float, ...] = (0.95, 0.975, 0.99, 0.995),
    window_sizes: tuple[int, ...] = (500, 1000),
    minimum_samples: tuple[int, ...] = (100, 200),
    production_threshold: float = 0.99,
) -> dict:
    """Replay raw scores through the production calibrator over fixed configs."""
    for score in raw_scores:
        if not isfinite(float(score)):
            raise ValueError("Calibration input scores must be finite.")
    if not 0 < production_threshold <= 1:
        raise ValueError("production_threshold must be in (0, 1].")
    scenarios = []
    for window_size in window_sizes:
        for min_samples in minimum_samples:
            if not 1 <= min_samples <= window_size:
                continue
            calibrator = OnlineScoreCalibrator(
                window_size=window_size,
                min_calibration_samples=min_samples,
                alert_threshold=production_threshold,
            )
            calibrated: list[float] = []
            readiness: list[bool] = []
            for score in raw_scores:
                result = calibrator.process(score)
                calibrated.append(float(result.calibrated_score))
                readiness.append(result.is_ready)
            threshold_comparison = {}
            for threshold in thresholds:
                count = sum(
                    value >= threshold
                    for value, ready in zip(
                        calibrated, readiness, strict=True
                    )
                    if ready
                )
                ready_count = sum(readiness)
                threshold_comparison[str(threshold)] = {
                    "alert_count": count,
                    "alert_rate": count / ready_count if ready_count else None,
                }
            production_alerts = sum(
                value >= production_threshold
                for value, ready in zip(calibrated, readiness, strict=True)
                if ready
            )
            scenarios.append({
                "window_size": window_size,
                "minimum_calibration_samples": min_samples,
                "readiness_count": sum(readiness),
                "not_ready_count": len(readiness) - sum(readiness),
                "calibrated_score_distribution": _summary(calibrated),
                "threshold_comparison": threshold_comparison,
                "production_threshold": production_threshold,
                "production_threshold_alert_count_after_readiness": production_alerts,
            })
    return {
        "input_score_count": len(raw_scores),
        "production_threshold": production_threshold,
        "scenarios": scenarios,
        "supervised_metrics": {
            "precision": None,
            "recall": None,
            "false_positive_rate": None,
            "false_negatives": None,
            "missed_event_rate": None,
            "f1": None,
            "reason": (
                "No independently verified event labels and matching "
                "horizon were supplied."
            ),
        },
        "interpretation": (
            "Calibrated scores are conformal/anomaly ranking scores, not probabilities "
            "that a real market event will occur."
        ),
    }
