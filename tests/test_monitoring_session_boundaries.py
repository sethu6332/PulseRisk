from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from pulserisk.detection.online_iforest import AnomalyResult
from pulserisk.detection.processor import MarketAnomalyProcessor
from pulserisk.features.market_features import MarketFeatures
from pulserisk.features.processor import MarketFeatureProcessor


class FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class FakeSession:
    def __init__(self, rows):
        self.rows = rows

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    def begin(self):
        return self

    async def scalars(self, statement):
        return FakeResult(self.rows)


class FakeSessionFactory:
    def __init__(self, rows):
        self.rows = rows

    def __call__(self):
        return FakeSession(self.rows)


def candle_row(open_time, index):
    price = Decimal("65000") + Decimal(index) / Decimal("10")
    return SimpleNamespace(
        exchange="binance",
        market_type="spot",
        symbol="BTCUSDT",
        interval="1m",
        open_time=open_time,
        close_time=open_time + timedelta(minutes=1) - timedelta(milliseconds=1),
        open=price,
        high=price + Decimal("5"),
        low=price - Decimal("5"),
        close=price + Decimal("1"),
        volume=Decimal("2"),
        quote_volume=Decimal("130000"),
        buy_volume=Decimal("1.2"),
        sell_volume=Decimal("0.8"),
        trade_count=10 + index % 3,
        is_finalized=True,
    )


def market_features(feature_time):
    return MarketFeatures(
        symbol="BTCUSDT",
        feature_time=feature_time,
        log_return_1m=0.01,
        volatility_5m=0.01,
        volatility_15m=0.02,
        volatility_1h=0.03,
        return_1h=0.01,
        relative_volume_1m=1.2,
        volume_imbalance_1m=0.1,
        trade_count_ratio=1.1,
    )


@pytest.mark.asyncio
async def test_feature_processor_never_reemits_the_latest_pre_session_candle(
    monkeypatch,
):
    start = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
    rows = [
        candle_row(start + timedelta(minutes=index), index)
        for index in range(60, -1, -1)
    ]
    upsert = AsyncMock()
    monkeypatch.setattr("pulserisk.features.processor.upsert_feature", upsert)
    processor = MarketFeatureProcessor(session_factory=FakeSessionFactory(rows))

    result = await processor.process_latest(
        "BTCUSDT",
        min_candle_open_time=start + timedelta(minutes=61),
    )

    assert result is None
    upsert.assert_not_awaited()


@pytest.mark.asyncio
async def test_feature_worker_only_creates_features_for_new_session_candles(
    monkeypatch,
):
    start = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
    rows = [
        candle_row(start + timedelta(minutes=index), index)
        for index in range(62)
    ]
    upsert = AsyncMock(return_value=True)
    monkeypatch.setattr("pulserisk.features.processor.upsert_feature", upsert)
    processor = MarketFeatureProcessor(session_factory=FakeSessionFactory(rows))

    first_live_open = start + timedelta(minutes=60)
    first_live_feature = first_live_open + timedelta(minutes=1)
    result = await processor.process_pending(
        "BTCUSDT",
        min_candle_open_time=first_live_open,
        after_feature_time=first_live_feature - timedelta(microseconds=1),
    )

    assert [item.feature_time for item in result] == [
        first_live_feature,
        first_live_feature + timedelta(minutes=1),
    ]
    assert upsert.await_count == 2


@pytest.mark.asyncio
async def test_detector_and_calibrator_baselines_stop_at_session_start(monkeypatch):
    session_start = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
    live_feature = market_features(session_start + timedelta(minutes=2))

    class WarmupDetector:
        def bootstrap(self, history):
            self.history = list(history)

        def process(self, features):
            return AnomalyResult(score=None, is_warmup=True, samples_seen=1)

    detector = WarmupDetector()
    processor = MarketAnomalyProcessor(
        session_factory=FakeSessionFactory([]),
        detector_factory=lambda: detector,
    )
    bootstrap_detector = AsyncMock()
    bootstrap_calibrator = AsyncMock()
    processor._bootstrap_detector = bootstrap_detector
    processor._bootstrap_calibrator = bootstrap_calibrator

    result = await processor.process_features(
        live_feature,
        baseline_before=session_start,
    )

    assert result.anomaly.is_warmup is True
    assert bootstrap_detector.await_args.args[2] == session_start
    assert bootstrap_calibrator.await_args.args[2] == session_start


async def test_startup_history_only_repairs_missing_pre_live_minutes():
    from pulserisk.ingestion.kline_service import BinanceKlineIngestor

    start = datetime(2024, 1, 1, tzinfo=UTC)
    minute = timedelta(minutes=1)
    boundary = start + 60 * minute
    stored = [start + i * minute for i in range(60) if i not in (1, 59)]
    processor = AsyncMock()

    async def history(symbol, interval, first, last):
        assert first == int((start + minute).timestamp() * 1000)
        assert last == int(boundary.timestamp() * 1000) - 1
        yield [candle_row(start + i * minute, i) for i in range(61)]

    ingestor = BinanceKlineIngestor(
        stream=SimpleNamespace(symbol="BTCUSDT"),
        session_factory=FakeSessionFactory(stored),
        history_client=SimpleNamespace(iter_candles=history),
        candle_processor=processor,
    )
    assert await ingestor.backfill_feature_context(boundary) == 0
    saved = processor.process_minute_candles.await_args.args[0]
    assert [r.open_time for r in saved] == [start + minute, boundary - minute]
    stored.extend(r.open_time for r in saved)
    ingestor.history_client = None
    assert await ingestor.backfill_feature_context(boundary) == 0
    processor.process_minute_candles.assert_awaited_once()


async def test_ingestion_restart_moves_existing_feature_worker_floor(monkeypatch):
    import asyncio

    from pulserisk.monitoring import MonitoringLifecycleController, MonitoringSession

    start = datetime(2024, 1, 1, tzinfo=UTC)
    controller = MonitoringLifecycleController()
    session = MonitoringSession("old", start, start, start + timedelta(minutes=1))
    controller._live_floor = start + timedelta(hours=2)
    process = AsyncMock(side_effect=asyncio.CancelledError())
    monkeypatch.setattr(MarketFeatureProcessor, "process_pending", process)
    with pytest.raises(asyncio.CancelledError):
        await controller._run_features(session)
    assert process.await_args.kwargs["min_candle_open_time"] == controller._live_floor
