from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from pulserisk.detection.online_iforest import (
    FEATURE_NAMES,
    AnomalyResult,
)
from pulserisk.detection.processor import MarketAnomalyProcessor


def make_features(symbol="BTCUSDT", feature_time=None):
    values = {name: 0.01 * (index + 1) for index, name in enumerate(FEATURE_NAMES)}
    return SimpleNamespace(
        **values,
        symbol=symbol,
        feature_version="v1",
        feature_time=feature_time or datetime(2026, 12, 1, tzinfo=UTC),
    )


class FakeFeatureProcessor:
    def __init__(self, features):
        self.features = features

    async def process_latest(self, symbol):
        return self.features[symbol]


class FakeDetector:
    window_size = 2048

    def __init__(self, result):
        self.result = result
        self.calls = []
        self.history = []

    def bootstrap(self, history):
        self.history = list(history)

    def process(self, features):
        self.calls.append(features)
        return self.result


class FakeScalarResult:
    def all(self):
        return []


def make_session_factory():
    class FakeSession:
        async def scalars(self, statement):
            return FakeScalarResult()

        @asynccontextmanager
        async def begin(self):
            yield

    @asynccontextmanager
    async def session_context():
        yield FakeSession()

    return session_context


@pytest.mark.asyncio
async def test_warmup_does_not_save_score(monkeypatch):
    features = {"BTCUSDT": make_features()}
    detector = FakeDetector(AnomalyResult(None, True, 1))
    save_score = AsyncMock()

    monkeypatch.setattr(
        "pulserisk.detection.processor.insert_model_score",
        save_score,
    )

    processor = MarketAnomalyProcessor(
        session_factory=make_session_factory(),
        feature_processor=FakeFeatureProcessor(features),
        detector_factory=lambda: detector,
    )

    result = await processor.process_latest("BTCUSDT")

    assert result is not None
    assert result.anomaly.is_warmup is True
    assert result.score_saved is False
    save_score.assert_not_awaited()


@pytest.mark.asyncio
async def test_anomaly_score_is_persisted(monkeypatch):
    features = {"BTCUSDT": make_features()}
    detector = FakeDetector(AnomalyResult(0.87, False, 61))
    save_score = AsyncMock(return_value=True)

    monkeypatch.setattr(
        "pulserisk.detection.processor.insert_model_score",
        save_score,
    )
    monkeypatch.setattr(
        "pulserisk.detection.processor.get_model_score",
        AsyncMock(return_value=MagicMock(id=123)),
    )

    processor = MarketAnomalyProcessor(
        session_factory=make_session_factory(),
        feature_processor=FakeFeatureProcessor(features),
        detector_factory=lambda: detector,
    )

    result = await processor.process_latest("BTCUSDT")

    assert result is not None
    assert result.anomaly.score == 0.87
    assert result.score_saved is True

    saved_values = save_score.await_args.kwargs
    assert saved_values["symbol"] == "BTCUSDT"
    assert saved_values["score"] == 0.87
    assert saved_values["samples_seen"] == 61
    assert set(saved_values["feature_snapshot"]) == set(FEATURE_NAMES)


@pytest.mark.asyncio
async def test_each_symbol_gets_independent_detector(monkeypatch):
    features = {
        "BTCUSDT": make_features("BTCUSDT"),
        "ETHUSDT": make_features("ETHUSDT"),
    }
    detectors = []

    def detector_factory():
        detector = FakeDetector(AnomalyResult(None, True, 1))
        detectors.append(detector)
        return detector

    processor = MarketAnomalyProcessor(
        session_factory=make_session_factory(),
        feature_processor=FakeFeatureProcessor(features),
        detector_factory=detector_factory,
    )

    await processor.process_latest("BTCUSDT")
    await processor.process_latest("ETHUSDT")

    assert len(detectors) == 2
    assert len(detectors[0].calls) == 1
    assert len(detectors[1].calls) == 1
    assert detectors[0] is not detectors[1]


@pytest.mark.asyncio
async def test_same_feature_time_is_not_scored_twice(monkeypatch):
    features = {"BTCUSDT": make_features()}
    detector = FakeDetector(AnomalyResult(0.75, False, 61))
    save_score = AsyncMock(return_value=True)

    monkeypatch.setattr(
        "pulserisk.detection.processor.insert_model_score",
        save_score,
    )
    monkeypatch.setattr(
        "pulserisk.detection.processor.get_model_score",
        AsyncMock(return_value=MagicMock(id=123)),
    )

    processor = MarketAnomalyProcessor(
        session_factory=make_session_factory(),
        feature_processor=FakeFeatureProcessor(features),
        detector_factory=lambda: detector,
    )

    first = await processor.process_latest("BTCUSDT")
    second = await processor.process_latest("BTCUSDT")

    assert first.score_saved is True
    assert second.score_saved is True
    assert len(detector.calls) == 1
    save_score.assert_awaited_once()


@pytest.mark.asyncio
async def test_out_of_range_score_is_rejected(monkeypatch):
    features = {"BTCUSDT": make_features()}
    detector = FakeDetector(AnomalyResult(1.5, False, 61))
    save_score = AsyncMock()

    monkeypatch.setattr(
        "pulserisk.detection.processor.insert_model_score",
        save_score,
    )

    processor = MarketAnomalyProcessor(
        session_factory=make_session_factory(),
        feature_processor=FakeFeatureProcessor(features),
        detector_factory=lambda: detector,
    )

    with pytest.raises(ValueError, match="Invalid anomaly score"):
        await processor.process_latest("BTCUSDT")

    save_score.assert_not_awaited()
