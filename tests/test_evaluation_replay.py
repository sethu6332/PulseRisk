from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from pulserisk.evaluation.detection import run_chronological_replay
from pulserisk.features.market_features import MarketFeatures


class FakeDetector:
    instances = 0

    def __init__(self):
        type(self).instances += 1
        self.samples_seen = 0

    def process(self, features):
        self.samples_seen += 1
        return SimpleNamespace(
            score=0.2 + self.samples_seen / 100,
            is_warmup=False,
            samples_seen=self.samples_seen,
        )


class FakeCalibrator:
    instances = 0

    def __init__(self):
        type(self).instances += 1

    def process(self, score):
        return SimpleNamespace(
            calibrated_score=score,
            is_anomaly=score > 0.5,
        )


def features(symbol, timestamp, volatility=0.001):
    return MarketFeatures(
        symbol=symbol,
        feature_time=timestamp,
        feature_version="test-v1",
        log_return_1m=0.001,
        volatility_5m=volatility,
        volatility_15m=volatility,
        volatility_1h=volatility,
        return_1h=0.002,
        relative_volume_1m=1.5,
        volume_imbalance_1m=0.2,
        trade_count_ratio=1.2,
    )


def test_replay_uses_separate_state_per_symbol_and_tracks_gaps():
    FakeDetector.instances = 0
    FakeCalibrator.instances = 0
    start = datetime(2026, 1, 1, tzinfo=UTC)
    observations = [
        features("BTCUSDT", start),
        features("ETHUSDT", start),
        features("BTCUSDT", start + timedelta(minutes=1)),
        features("ETHUSDT", start + timedelta(minutes=1)),
        features("BTCUSDT", start + timedelta(minutes=4)),
        features("ETHUSDT", start + timedelta(minutes=4)),
    ]

    result = run_chronological_replay(
        observations,
        detector_factory=FakeDetector,
        calibrator_factory=FakeCalibrator,
    )

    assert result["sample_counts"]["observations"] == 6
    assert result["sample_counts"]["gap_events"] == 2
    assert result["sample_counts"]["missing_intervals"] == 4
    assert result["per_symbol"]["BTCUSDT"]["observations"] == 3
    assert result["per_symbol"]["ETHUSDT"]["observations"] == 3
    assert FakeDetector.instances == 4
    assert FakeCalibrator.instances == 4
    assert all(
        item["state_action"] == "reset_detector_and_calibrator"
        for item in result["gaps"]
    )


def test_replay_rejects_out_of_order_observations():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    with pytest.raises(ValueError, match="chronologically ordered"):
        run_chronological_replay([
            features("BTCUSDT", start + timedelta(minutes=2)),
            features("BTCUSDT", start),
        ], detector_factory=FakeDetector, calibrator_factory=FakeCalibrator)


def test_replay_rejects_naive_timestamps():
    with pytest.raises(ValueError, match="timezone-aware"):
        run_chronological_replay([
            features("BTCUSDT", datetime(2026, 1, 1)),
        ], detector_factory=FakeDetector, calibrator_factory=FakeCalibrator)


def test_replay_reports_per_regime_rates_and_symbol_completeness():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    observations = [
        features("BTCUSDT", start + timedelta(minutes=index), 0.0001)
        for index in range(3)
    ]
    result = run_chronological_replay(
        observations,
        detector_factory=FakeDetector,
        calibrator_factory=FakeCalibrator,
    )

    quiet = result["regime_summary"]["quiet"]
    btc = result["per_symbol"]["BTCUSDT"]
    assert quiet["observations"] == 3
    assert quiet["scored_observations"] == 3
    assert quiet["alert_rate_per_scored_observation"] is not None
    assert btc["expected_minute_intervals"] == 3
    assert btc["observed_minute_intervals"] == 3
    assert btc["coverage_ratio"] == 1.0
