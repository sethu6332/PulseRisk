"""Chronological, per-symbol prequential detector replay."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import isfinite
from statistics import fmean

from pulserisk.detection.calibration import OnlineScoreCalibrator
from pulserisk.detection.online_iforest import OnlineMarketDetector
from pulserisk.features.market_features import MarketFeatures


@dataclass(frozen=True)
class ReplayPoint:
    symbol: str
    feature_time: datetime
    raw_score: float | None
    calibrated_score: float | None
    is_warmup: bool
    is_alert: bool
    regime: str
    samples_seen: int


def market_regime(features: MarketFeatures) -> str:
    """Assign a fixed, documented volatility regime; thresholds are not fitted."""
    value = float(features.volatility_1h)
    if not isfinite(value) or value < 0:
        raise ValueError("volatility_1h must be finite and non-negative.")
    if value < 0.0005:
        return "quiet"
    if value < 0.002:
        return "normal"
    if value < 0.005:
        return "elevated"
    return "extreme"


def _distribution(values: list[float]) -> dict[str, float | int] | None:
    if not values:
        return None
    ordered = sorted(values)

    def quantile(fraction: float) -> float:
        position = (len(ordered) - 1) * fraction
        lower = int(position)
        upper = min(lower + 1, len(ordered) - 1)
        weight = position - lower
        return ordered[lower] * (1 - weight) + ordered[upper] * weight

    return {
        "count": len(ordered),
        "mean": fmean(ordered),
        "min": ordered[0],
        "p50": quantile(0.50),
        "p90": quantile(0.90),
        "p95": quantile(0.95),
        "p99": quantile(0.99),
        "max": ordered[-1],
    }


def run_chronological_replay(
    observations: Iterable[MarketFeatures],
    *,
    detector_factory: Callable[[], OnlineMarketDetector] = OnlineMarketDetector,
    calibrator_factory: Callable[[], OnlineScoreCalibrator] = OnlineScoreCalibrator,
) -> dict:
    """Replay features in chronological order, resetting state after each gap.

    A gap is never interpolated. A symbol's detector and calibrator are reset
    after a gap larger than one minute, then the detector warmup starts again.
    Detector.process performs the production prequential score/update step.
    """
    points: list[ReplayPoint] = []
    gaps: list[dict] = []
    detectors: dict[str, OnlineMarketDetector] = {}
    calibrators: dict[str, OnlineScoreCalibrator] = {}
    previous_by_symbol: dict[str, datetime] = {}
    previous_global: datetime | None = None
    raw_scores: list[float] = []
    calibrated_scores: list[float] = []
    regime_counts: Counter[str] = Counter()
    regime_scored: Counter[str] = Counter()
    regime_alerts: Counter[str] = Counter()
    warmup_count = 0

    for features in observations:
        timestamp = features.feature_time
        if not isinstance(timestamp, datetime):
            raise ValueError("Replay feature_time must be a datetime.")
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("Replay timestamps must be timezone-aware.")
        if previous_global is not None and timestamp < previous_global:
            raise ValueError("Replay observations must be chronologically ordered.")
        previous_global = timestamp

        symbol = features.symbol.strip().upper()
        if not symbol:
            raise ValueError("Replay symbol cannot be empty.")
        previous = previous_by_symbol.get(symbol)
        if previous is not None:
            delta = timestamp - previous
            if delta <= timedelta(0):
                raise ValueError("Per-symbol feature timestamps must be increasing.")
            if delta > timedelta(minutes=1):
                missing = max(0, int(delta.total_seconds() // 60) - 1)
                gaps.append({
                    "symbol": symbol,
                    "previous_time": previous.isoformat(),
                    "next_time": timestamp.isoformat(),
                    "gap_seconds": delta.total_seconds(),
                    "missing_minute_intervals": missing,
                    "state_action": "reset_detector_and_calibrator",
                })
                detectors[symbol] = detector_factory()
                calibrators[symbol] = calibrator_factory()
        previous_by_symbol[symbol] = timestamp

        if symbol not in detectors:
            detectors[symbol] = detector_factory()
            calibrators[symbol] = calibrator_factory()
        detector = detectors[symbol]
        calibrator = calibrators[symbol]
        regime = market_regime(features)
        regime_counts[regime] += 1
        anomaly = detector.process(features)
        calibrated = None
        is_alert = False
        if anomaly.score is None:
            warmup_count += 1
        else:
            raw_scores.append(float(anomaly.score))
            regime_scored[regime] += 1
            calibration = calibrator.process(float(anomaly.score))
            calibrated = float(calibration.calibrated_score)
            calibrated_scores.append(calibrated)
            is_alert = calibration.is_anomaly
            if is_alert:
                regime_alerts[regime] += 1

        points.append(ReplayPoint(
            symbol=symbol,
            feature_time=timestamp,
            raw_score=float(anomaly.score) if anomaly.score is not None else None,
            calibrated_score=calibrated,
            is_warmup=anomaly.is_warmup,
            is_alert=is_alert,
            regime=regime,
            samples_seen=anomaly.samples_seen,
        ))

    scored = len(raw_scores)
    alert_count = sum(point.is_alert for point in points)
    days = {
        point.feature_time.astimezone(UTC).date().isoformat()
        for point in points
        if point.raw_score is not None
    }
    symbols = sorted({point.symbol for point in points})
    per_symbol = {}
    for symbol in symbols:
        subset = [point for point in points if point.symbol == symbol]
        symbol_raw = [
            point.raw_score
            for point in subset
            if point.raw_score is not None
        ]
        symbol_times = [point.feature_time for point in subset]
        expected_minutes = (
            int(
                (max(symbol_times) - min(symbol_times)).total_seconds()
                // 60
            ) + 1
            if symbol_times
            else 0
        )
        observed_minutes = len(symbol_times)
        symbol_alerts = sum(point.is_alert for point in subset)
        per_symbol[symbol] = {
            "observations": len(subset),
            "warmup_observations": sum(point.is_warmup for point in subset),
            "scored_observations": len(symbol_raw),
            "alert_count": symbol_alerts,
            "alert_rate_per_scored_observation": (
                symbol_alerts / len(symbol_raw) if symbol_raw else None
            ),
            "expected_minute_intervals": expected_minutes,
            "observed_minute_intervals": observed_minutes,
            "missing_minute_intervals": max(
                0, expected_minutes - observed_minutes
            ),
            "coverage_ratio": (
                observed_minutes / expected_minutes
                if expected_minutes
                else None
            ),
            "raw_score_distribution": _distribution(symbol_raw),
        }

    regime_summary = {
        regime: {
            "observations": regime_counts[regime],
            "scored_observations": regime_scored[regime],
            "alert_count": regime_alerts[regime],
            "alert_rate_per_scored_observation": (
                regime_alerts[regime] / regime_scored[regime]
                if regime_scored[regime]
                else None
            ),
        }
        for regime in sorted(regime_counts)
    }

    return {
        "sample_counts": {
            "observations": len(points),
            "scored_observations": scored,
            "warmup_observations": warmup_count,
            "alerts": alert_count,
            "symbols": len(symbols),
            "missing_intervals": sum(gap["missing_minute_intervals"] for gap in gaps),
            "gap_events": len(gaps),
        },
        "raw_score_distribution": _distribution(raw_scores),
        "calibrated_score_distribution": _distribution(calibrated_scores),
        "detection_frequency_per_day": alert_count / max(len(days), 1),
        "detection_frequency_per_scored_observation": (
            alert_count / scored if scored else None
        ),
        "regime_observations": dict(regime_counts),
        "regime_alerts": dict(regime_alerts),
        "regime_summary": regime_summary,
        "per_symbol": per_symbol,
        "gaps": gaps,
        "points": [
            {
                **point.__dict__,
                "feature_time": point.feature_time.astimezone(UTC).isoformat(),
            }
            for point in points
        ],
        "limitations": [
            "No event labels were supplied; precision and recall are not evaluable.",
            "Regime cutoffs are fixed definitions, not fitted or validated boundaries.",
            (
                "A gap resets symbol detector and calibrator state; "
                "no missing candle is interpolated."
            ),
            (
                "Historical observations must be ordered and feature-engineered "
                "without future leakage."
            ),
        ],
    }
