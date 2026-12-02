from types import SimpleNamespace

import pytest

from pulserisk.detection.investigation import (
    build_investigation_evidence,
)


def make_features(**overrides):
    values = {
        "symbol": "BTCUSDT",
        "feature_version": "v1",
        "log_return_1m": 0.002,
        "volatility_5m": 0.001,
        "volatility_15m": 0.002,
        "volatility_1h": 0.003,
        "return_1h": 0.01,
        "relative_volume_1m": 1.8,
        "volume_imbalance_1m": 0.35,
        "trade_count_ratio": 1.5,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_investigation_contains_market_context():
    evidence = build_investigation_evidence(
        make_features(),
        raw_score=0.35,
        calibrated_score=0.996,
        alert_threshold=0.99,
    )

    assert evidence["symbol"] == "BTCUSDT"
    assert evidence["schema_version"] == "1.0"
    assert evidence["market_context"]["one_minute_direction"] == "up"
    assert evidence["market_context"]["volume_state"] == "above_baseline"
    assert evidence["market_context"]["order_flow"] == "buyer_initiated_volume_dominant"
    assert len(evidence["observations"]) == 5


def test_investigation_identifies_negative_market_direction():
    features = make_features(
        log_return_1m=-0.003,
        volume_imbalance_1m=-0.4,
        relative_volume_1m=0.5,
        trade_count_ratio=0.7,
    )

    evidence = build_investigation_evidence(
        features,
        raw_score=0.4,
        calibrated_score=0.999,
        alert_threshold=0.99,
    )

    context = evidence["market_context"]

    assert context["one_minute_direction"] == "down"
    assert context["volume_state"] == "below_baseline"
    assert context["trade_activity"] == "below_baseline"
    assert context["order_flow"] == "seller_initiated_volume_dominant"


def test_investigation_handles_flat_market():
    evidence = build_investigation_evidence(
        make_features(log_return_1m=0, volume_imbalance_1m=0),
        raw_score=0.3,
        calibrated_score=0.995,
        alert_threshold=0.99,
    )

    context = evidence["market_context"]

    assert context["one_minute_direction"] == "flat"
    assert context["order_flow"] == "balanced_or_zero"


@pytest.mark.parametrize(
    "overrides",
    [
        {"relative_volume_1m": -1},
        {"trade_count_ratio": -1},
        {"volume_imbalance_1m": 1.5},
        {"log_return_1m": float("nan")},
    ],
)
def test_invalid_market_features_rejected(overrides):
    with pytest.raises(ValueError):
        build_investigation_evidence(
            make_features(**overrides),
            raw_score=0.3,
            calibrated_score=0.995,
            alert_threshold=0.99,
        )


def test_invalid_model_score_rejected():
    with pytest.raises(ValueError):
        build_investigation_evidence(
            make_features(),
            raw_score=1.5,
            calibrated_score=0.995,
            alert_threshold=0.99,
        )


def test_evidence_includes_interpretation_limitation():
    evidence = build_investigation_evidence(
        make_features(),
        raw_score=0.3,
        calibrated_score=0.995,
        alert_threshold=0.99,
    )

    assert "do not establish causation" in evidence["limitations"]
