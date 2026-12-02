import pytest

from pulserisk.detection.online_iforest import OnlineMarketDetector
from pulserisk.features.market_features import MarketFeatures


def make_features(value=0.01):
    return MarketFeatures(
        symbol="BTCUSDT",
        feature_time=None,
        log_return_1m=value,
        volatility_5m=0.002,
        volatility_15m=0.003,
        volatility_1h=0.004,
        return_1h=0.02,
        relative_volume_1m=2.5,
        volume_imbalance_1m=0.3,
        trade_count_ratio=1.5,
    )


def test_warmup():
    detector = OnlineMarketDetector(warmup_samples=3)

    for _ in range(3):
        result = detector.process(make_features())

        assert result.score is None
        assert result.is_warmup


def test_model_generates_anomaly_score():
    detector = OnlineMarketDetector(
        warmup_samples=3,
        num_trees=10,
        max_leaf_samples=2,
        random_state=42,
    )

    for _ in range(3):
        detector.process(make_features())

    result = detector.process(make_features(0.05))

    assert result.score is not None
    assert 0 <= result.score <= 1
    assert not result.is_warmup


def test_sample_counter():
    detector = OnlineMarketDetector(warmup_samples=2)

    detector.process(make_features())
    result = detector.process(make_features())

    assert result.samples_seen == 2


def test_invalid_warmup():
    with pytest.raises(ValueError):
        OnlineMarketDetector(warmup_samples=-1)


def test_non_finite_features_rejected():
    detector = OnlineMarketDetector()

    with pytest.raises(ValueError):
        detector.process(make_features(float("nan")))
