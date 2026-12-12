from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from math import isfinite
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pulserisk.detection.calibration import (
    CalibrationResult,
    OnlineScoreCalibrator,
)
from pulserisk.detection.incident_service import sync_market_incidents
from pulserisk.detection.online_iforest import (
    FEATURE_NAMES,
    AnomalyResult,
    OnlineMarketDetector,
)
from pulserisk.detection.severity import classify_severity
from pulserisk.features.market_features import MarketFeatures
from pulserisk.features.processor import MarketFeatureProcessor
from pulserisk.storage.alert_repository import create_alert
from pulserisk.storage.database import SessionFactory
from pulserisk.storage.models import MarketFeatureRecord, ModelScoreRecord
from pulserisk.storage.score_repository import (
    get_model_score,
    insert_model_score,
)

CALIBRATION_WINDOW_SIZE = 1000
MIN_CALIBRATION_SAMPLES = 200
ALERT_THRESHOLD = 0.99


@dataclass(frozen=True)
class AnomalyProcessingResult:
    features: MarketFeatures
    anomaly: AnomalyResult
    calibration: CalibrationResult | None
    score_saved: bool
    alert_id: int | None = None
    alert_created: bool = False
    severity: str | None = None


class MarketAnomalyProcessor:
    """Coordinate bootstrap, detection, calibration, and alert storage."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] = SessionFactory,
        feature_processor: MarketFeatureProcessor | None = None,
        detector_factory: Callable[[], OnlineMarketDetector] = (OnlineMarketDetector),
        model_name: str = "online_iforest",
        model_version: str = "1.0",
        model_parameters: Mapping[str, Any] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.feature_processor = feature_processor or MarketFeatureProcessor(
            session_factory=session_factory
        )
        self.detector_factory = detector_factory
        self.model_name = model_name
        self.model_version = model_version
        self.model_parameters = dict(
            model_parameters
            or {
                "library": "PySAD",
                "detector": "OnlineIsolationForest",
                "num_trees": 100,
                "max_leaf_samples": 32,
                "window_size": 2048,
                "warmup_samples": 60,
                "random_state": 42,
            }
        )

        self._detectors: dict[str, OnlineMarketDetector] = {}
        self._calibrators: dict[str, OnlineScoreCalibrator] = {}
        self._last_results: dict[str, tuple[AnomalyProcessingResult, bool]] = {}

    @staticmethod
    def _to_market_features(row: MarketFeatureRecord) -> MarketFeatures:
        return MarketFeatures(
            symbol=row.symbol,
            feature_time=row.feature_time,
            log_return_1m=float(row.log_return_1m),
            volatility_5m=float(row.volatility_5m),
            volatility_15m=float(row.volatility_15m),
            volatility_1h=float(row.volatility_1h),
            return_1h=float(row.return_1h),
            relative_volume_1m=float(row.relative_volume_1m),
            volume_imbalance_1m=float(row.volume_imbalance_1m),
            trade_count_ratio=float(row.trade_count_ratio),
            feature_version=row.feature_version,
        )

    async def _bootstrap_detector(
        self,
        detector: OnlineMarketDetector,
        symbol: str,
        before,
        feature_version: str,
    ) -> None:
        statement = (
            select(MarketFeatureRecord)
            .where(
                MarketFeatureRecord.exchange == "binance",
                MarketFeatureRecord.market_type == "spot",
                MarketFeatureRecord.symbol == symbol,
                MarketFeatureRecord.feature_time < before,
                MarketFeatureRecord.feature_version == feature_version,
            )
            .order_by(MarketFeatureRecord.feature_time.desc())
            .limit(detector.window_size)
        )

        async with self.session_factory() as session:
            rows = list((await session.scalars(statement)).all())

        history = [self._to_market_features(row) for row in reversed(rows)]
        detector.bootstrap(history)

    async def _bootstrap_calibrator(
        self,
        calibrator: OnlineScoreCalibrator,
        symbol: str,
        before,
        feature_version: str,
    ) -> None:
        """Seed calibration from earlier persisted raw scores."""

        statement = (
            select(ModelScoreRecord.score)
            .where(
                ModelScoreRecord.exchange == "binance",
                ModelScoreRecord.market_type == "spot",
                ModelScoreRecord.symbol == symbol,
                ModelScoreRecord.model_name == self.model_name,
                ModelScoreRecord.model_version == self.model_version,
                ModelScoreRecord.feature_version == feature_version,
                ModelScoreRecord.feature_time < before,
            )
            .order_by(ModelScoreRecord.feature_time.desc())
            .limit(calibrator.window_size)
        )

        async with self.session_factory() as session:
            rows = list((await session.scalars(statement)).all())

        calibrator.fit(reversed(rows))

    async def _save_score(
        self,
        result: AnomalyProcessingResult,
    ) -> AnomalyProcessingResult:
        """Save the raw score and any qualifying alert atomically."""

        features = result.features
        anomaly = result.anomaly

        if anomaly.score is None:
            return result

        feature_snapshot = {
            name: float(getattr(features, name)) for name in FEATURE_NAMES
        }

        alert_id = None
        severity = None

        async with self.session_factory() as session:
            async with session.begin():
                inserted = await insert_model_score(
                    session,
                    exchange="binance",
                    market_type="spot",
                    symbol=features.symbol.upper(),
                    feature_time=features.feature_time,
                    model_name=self.model_name,
                    model_version=self.model_version,
                    feature_version=features.feature_version,
                    score=float(anomaly.score),
                    samples_seen=anomaly.samples_seen,
                    feature_snapshot=feature_snapshot,
                    model_parameters=self.model_parameters,
                )

                score_record = await get_model_score(
                    session,
                    exchange="binance",
                    market_type="spot",
                    symbol=features.symbol.upper(),
                    feature_time=features.feature_time,
                    model_name=self.model_name,
                    model_version=self.model_version,
                )

                if score_record is None:
                    raise RuntimeError("Persisted model score was not found.")

                calibration = result.calibration

                if (
                    calibration is not None
                    and calibration.is_ready
                    and calibration.is_anomaly
                ):
                    severity = classify_severity(calibration.calibrated_score)

                    if severity is not None:
                        evidence = {
                            "raw_score": float(anomaly.score),
                            "calibrated_score": (calibration.calibrated_score),
                            "samples_seen": anomaly.samples_seen,
                            "feature_version": features.feature_version,
                            "model_name": self.model_name,
                            "model_version": self.model_version,
                            "features": feature_snapshot,
                        }

                        alert_id = await create_alert(
                            session,
                            model_score_id=score_record.id,
                            symbol=features.symbol,
                            feature_time=features.feature_time,
                            calibrated_score=(calibration.calibrated_score),
                            alert_threshold=ALERT_THRESHOLD,
                            severity=severity,
                            evidence=evidence,
                        )

                        if alert_id is not None:
                            await sync_market_incidents(session, features.symbol)

        return replace(
            result,
            score_saved=inserted,
            alert_id=alert_id,
            alert_created=alert_id is not None,
            severity=severity,
        )

    async def process_latest(
        self,
        symbol: str,
    ) -> AnomalyProcessingResult | None:
        """Compatibility helper: calculate and process the latest feature."""
        features = await self.feature_processor.process_latest(symbol)
        if features is None:
            return None
        return await self.process_features(features)

    async def process_features(
        self,
        features: MarketFeatures,
        *,
        baseline_before=None,
    ) -> AnomalyProcessingResult:
        """Score one persisted feature exactly once.

        baseline_before restricts detector and calibrator warm-up data to
        records that predate a monitoring session. Active-session observations
        are processed chronologically as live data.
        """
        symbol = features.symbol.upper()
        previous = self._last_results.get(symbol)
        if previous:
            previous_result, persistence_completed = previous
            previous_time = previous_result.features.feature_time
            if features.feature_time < previous_time:
                return previous_result
            if features.feature_time == previous_time:
                if persistence_completed:
                    return previous_result
                saved_result = await self._save_score(previous_result)
                self._last_results[symbol] = (saved_result, True)
                return saved_result

        detector = self._detectors.get(symbol)
        calibrator = self._calibrators.get(symbol)
        if detector is None:
            detector = self.detector_factory()
            calibrator = OnlineScoreCalibrator(
                window_size=CALIBRATION_WINDOW_SIZE,
                min_calibration_samples=MIN_CALIBRATION_SAMPLES,
                alert_threshold=ALERT_THRESHOLD,
            )
            history_cutoff = baseline_before or features.feature_time
            await self._bootstrap_detector(
                detector, symbol, history_cutoff, features.feature_version
            )
            await self._bootstrap_calibrator(
                calibrator, symbol, history_cutoff, features.feature_version
            )
            self._detectors[symbol] = detector
            self._calibrators[symbol] = calibrator

        if calibrator is None:
            raise RuntimeError("Calibrator was not initialized.")

        anomaly = detector.process(features)
        if anomaly.is_warmup or anomaly.score is None:
            result = AnomalyProcessingResult(
                features=features,
                anomaly=anomaly,
                calibration=None,
                score_saved=False,
            )
            self._last_results[symbol] = (result, True)
            return result

        score = float(anomaly.score)
        if not isfinite(score) or not 0.0 <= score <= 1.0:
            raise ValueError(f"Invalid anomaly score: {score}")

        calibration = calibrator.process(score)
        result = AnomalyProcessingResult(
            features=features,
            anomaly=anomaly,
            calibration=calibration,
            score_saved=False,
        )
        self._last_results[symbol] = (result, False)
        saved_result = await self._save_score(result)
        self._last_results[symbol] = (saved_result, True)
        return saved_result
