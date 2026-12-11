from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from pulserisk.detection.calibration import CalibrationResult
from pulserisk.detection.online_iforest import (
    FEATURE_NAMES,
    AnomalyResult,
)
from pulserisk.detection.processor import MarketAnomalyProcessor


class FakeFeatureProcessor:
    def __init__(self):
        self.features = SimpleNamespace(
            symbol="BTCUSDT",
            feature_time=datetime(2026, 12, 1, tzinfo=UTC),
            feature_version="v1",
            **{name: 0.01 * (index + 1) for index, name in enumerate(FEATURE_NAMES)},
        )

    async def process_latest(self, symbol):
        return self.features


class FakeDetector:
    def process(self, features):
        return AnomalyResult(0.35, False, 2049)


class FakeCalibrator:
    def __init__(self, result):
        self.result = result

    def process(self, raw_score):
        return self.result


class FakeSession:
    @asynccontextmanager
    async def begin(self):
        yield


@asynccontextmanager
async def fake_session_factory():
    yield FakeSession()


def make_processor(calibration):
    processor = MarketAnomalyProcessor(
        session_factory=fake_session_factory,
        feature_processor=FakeFeatureProcessor(),
    )

    processor._detectors["BTCUSDT"] = FakeDetector()
    processor._calibrators["BTCUSDT"] = FakeCalibrator(calibration)

    return processor


def patch_persistence(monkeypatch, alert_id=42):
    save_score = AsyncMock(return_value=True)
    get_score = AsyncMock(return_value=SimpleNamespace(id=77))
    save_alert = AsyncMock(return_value=alert_id)
    sync_incidents = AsyncMock(return_value=[])

    monkeypatch.setattr(
        "pulserisk.detection.processor.sync_market_incidents",
        sync_incidents,
    )
    monkeypatch.setattr(
        "pulserisk.detection.processor.insert_model_score",
        save_score,
    )
    monkeypatch.setattr(
        "pulserisk.detection.processor.get_model_score",
        get_score,
    )
    monkeypatch.setattr(
        "pulserisk.detection.processor.create_alert",
        save_alert,
    )

    return save_score, get_score, save_alert, sync_incidents


@pytest.mark.asyncio
async def test_qualifying_anomaly_creates_alert(monkeypatch):
    calibration = CalibrationResult(
        raw_score=0.35,
        calibrated_score=0.996,
        calibration_samples=1000,
        is_ready=True,
        is_anomaly=True,
    )

    save_score, get_score, save_alert, sync_incidents = patch_persistence(monkeypatch)
    processor = make_processor(calibration)

    result = await processor.process_latest("BTCUSDT")

    assert result is not None
    assert result.score_saved is True
    assert result.alert_created is True
    assert result.alert_id == 42
    assert result.severity == "high"

    save_score.assert_awaited_once()
    get_score.assert_awaited_once()

    alert_values = save_alert.await_args.kwargs
    assert alert_values["model_score_id"] == 77
    assert alert_values["symbol"] == "BTCUSDT"
    assert alert_values["severity"] == "high"
    assert alert_values["calibrated_score"] == 0.996
    sync_incidents.assert_awaited_once()
    assert sync_incidents.await_args.args[1] == "BTCUSDT"


@pytest.mark.asyncio
async def test_non_qualifying_anomaly_does_not_create_alert(monkeypatch):
    calibration = CalibrationResult(
        raw_score=0.35,
        calibrated_score=0.985,
        calibration_samples=1000,
        is_ready=True,
        is_anomaly=False,
    )

    save_score, _, save_alert, sync_incidents = patch_persistence(monkeypatch)
    processor = make_processor(calibration)

    result = await processor.process_latest("BTCUSDT")

    assert result is not None
    assert result.score_saved is True
    assert result.alert_created is False
    assert result.alert_id is None
    assert result.severity is None

    save_score.assert_awaited_once()
    save_alert.assert_not_awaited()
    sync_incidents.assert_not_awaited()


@pytest.mark.asyncio
async def test_duplicate_alert_is_not_reported_as_new(monkeypatch):
    calibration = CalibrationResult(
        raw_score=0.35,
        calibrated_score=0.996,
        calibration_samples=1000,
        is_ready=True,
        is_anomaly=True,
    )

    _, _, save_alert, sync_incidents = patch_persistence(monkeypatch, alert_id=None)
    processor = make_processor(calibration)

    result = await processor.process_latest("BTCUSDT")

    assert result is not None
    assert result.alert_created is False
    assert result.alert_id is None
    assert result.severity == "high"

    save_alert.assert_awaited_once()
    sync_incidents.assert_awaited_once()
    sync_incidents.assert_not_awaited()


@pytest.mark.asyncio
async def test_same_feature_timestamp_is_processed_once(monkeypatch):
    calibration = CalibrationResult(
        raw_score=0.35,
        calibrated_score=0.996,
        calibration_samples=1000,
        is_ready=True,
        is_anomaly=True,
    )

    save_score, _, save_alert, sync_incidents = patch_persistence(monkeypatch)
    processor = make_processor(calibration)

    first = await processor.process_latest("BTCUSDT")
    second = await processor.process_latest("BTCUSDT")

    assert first == second
    save_score.assert_awaited_once()
    save_alert.assert_awaited_once()
