"""Evaluation of the existing rolling conformal score calibrator."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from math import isfinite
from statistics import fmean

from pulserisk.detection.calibration import OnlineScoreCalibrator
from pulserisk.detection.severity import classify_severity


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
    contexts: Sequence[Mapping[str, str]] | None = None,
) -> dict:
    """Replay raw scores through the production calibrator over fixed configs."""
    for score in raw_scores:
        if not isfinite(float(score)):
            raise ValueError("Calibration input scores must be finite.")
    if not 0 < production_threshold <= 1:
        raise ValueError("production_threshold must be in (0, 1].")
    if contexts is not None and len(contexts) != len(raw_scores):
        raise ValueError("contexts must contain one item per raw score.")
    scenarios = []
    for window_size in window_sizes:
        for min_samples in minimum_samples:
            if not 1 <= min_samples <= window_size:
                continue
            calibrators: dict[str, OnlineScoreCalibrator] = {}
            calibrated: list[float] = []
            readiness: list[bool] = []
            for index, score in enumerate(raw_scores):
                symbol = (
                    str(contexts[index].get("symbol", "__default__"))
                    if contexts is not None
                    else "__default__"
                )
                if symbol not in calibrators:
                    calibrators[symbol] = OnlineScoreCalibrator(
                        window_size=window_size,
                        min_calibration_samples=min_samples,
                        alert_threshold=production_threshold,
                    )
                result = calibrators[symbol].process(score)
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
            ready_values = [
                value
                for value, ready in zip(calibrated, readiness, strict=True)
                if ready
            ]
            severity_counts = {
                "medium": 0,
                "high": 0,
                "critical": 0,
            }
            for value in ready_values:
                if value >= production_threshold:
                    severity = classify_severity(value)
                    if severity is not None:
                        severity_counts[severity] += 1

            context_breakdown: dict[
                str, dict[str, dict[str, float | int | None]]
            ] = {}
            if contexts is not None:
                for context_key in ("symbol", "regime"):
                    grouped: dict[str, dict[str, int]] = {}
                    for index, context in enumerate(contexts):
                        label = str(context.get(context_key, "unknown"))
                        bucket = grouped.setdefault(
                            label,
                            {"observations": 0, "ready": 0, "alerts": 0},
                        )
                        bucket["observations"] += 1
                        bucket["ready"] += int(readiness[index])
                        bucket["alerts"] += int(
                            readiness[index]
                            and calibrated[index] >= production_threshold
                        )
                    context_breakdown[context_key] = {
                        label: {
                            **counts,
                            "alert_rate": (
                                counts["alerts"] / counts["ready"]
                                if counts["ready"]
                                else None
                            ),
                        }
                        for label, counts in sorted(grouped.items())
                    }

            scenarios.append({
                "window_size": window_size,
                "minimum_calibration_samples": min_samples,
                "readiness_count": sum(readiness),
                "not_ready_count": len(readiness) - sum(readiness),
                "calibrated_score_distribution": _summary(calibrated),
                "ready_score_distribution": _summary(ready_values),
                "threshold_comparison": threshold_comparison,
                "production_threshold": production_threshold,
                "production_threshold_alert_count_after_readiness": production_alerts,
                "severity_distribution_after_readiness": severity_counts,
                "context_breakdown": context_breakdown,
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
