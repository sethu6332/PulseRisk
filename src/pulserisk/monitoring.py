"""Backend-owned lifecycle management for live market surveillance."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pulserisk.ingestion.ticker import (
    BinanceTickerStream,
    LivePriceCache,
    run_live_price_feed,
)
from pulserisk.runtime.retry import (
    is_transient_failure,
    run_with_bounded_retries,
)
from pulserisk.storage.database import SessionFactory
from pulserisk.storage.models import Candle, MarketFeatureRecord

logger = logging.getLogger(__name__)
WORKER_NAMES = (
    "kline_ingestion", "feature_processing", "anomaly_detection", "live_price_ticker"
)


class MonitoringAlreadyRunning(RuntimeError):
    """Raised when a second start is requested for an active session."""


@dataclass(frozen=True)
class MonitoringSession:
    session_id: str
    started_at: datetime
    first_live_candle_open_time: datetime
    first_live_feature_time: datetime


@dataclass
class WorkerRuntime:
    name: str
    status: str = "stopped"
    session_id: str | None = None
    started_at: datetime | None = None
    last_heartbeat: datetime | None = None
    context_status: str | None = None
    finished_at: datetime | None = None
    last_error: str | None = None


WorkerRunner = Callable[[MonitoringSession], Awaitable[None]]
BoundaryLoader = Callable[[], Awaitable[tuple[datetime | None, datetime | None]]]


def ceil_to_minute(value: datetime) -> datetime:
    """Return the first minute boundary not earlier than value."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Monitoring timestamps must be timezone-aware.")
    value = value.astimezone(UTC)
    rounded = value.replace(second=0, microsecond=0)
    return (
        rounded + timedelta(minutes=1)
        if value.second or value.microsecond
        else rounded
    )


class MonitoringLifecycleController:
    """Own ticker, ingestion, feature and detection workers for one API process.

    Each Start creates fresh candle/feature high-water marks. Startup never
    replays old signals. A bounded history read supplies feature context.
    """

    def __init__(
        self,
        *,
        symbol: str = "BTCUSDT",
        session_factory: async_sessionmaker[AsyncSession] = SessionFactory,
        price_cache: LivePriceCache | None = None,
        poll_interval: float = 1.0,
        boundary_loader: BoundaryLoader | None = None,
        worker_runners: Mapping[str, WorkerRunner] | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        boundary_max_retries: int = 2,
        boundary_retry_backoff_seconds: float = 0.1,
    ) -> None:
        if poll_interval <= 0:
            raise ValueError("poll_interval must be positive.")
        if not 0 <= boundary_max_retries <= 5:
            raise ValueError("boundary_max_retries must be between 0 and 5.")
        if boundary_retry_backoff_seconds < 0:
            raise ValueError("boundary_retry_backoff_seconds cannot be negative.")
        self.symbol = symbol.upper()
        self.price_cache = price_cache or LivePriceCache()
        self.session_factory = session_factory
        self.poll_interval = poll_interval
        self.clock = clock
        self.boundary_max_retries = boundary_max_retries
        self.boundary_retry_backoff_seconds = boundary_retry_backoff_seconds
        self.boundary_loader = boundary_loader or self._load_high_water_marks
        self.worker_runners = dict(worker_runners or self._default_worker_runners())
        if set(self.worker_runners) != set(WORKER_NAMES):
            raise ValueError(f"worker_runners must define exactly {WORKER_NAMES}.")
        self._lock = asyncio.Lock()
        self._feature_lock = asyncio.Lock()
        self._live_floor: datetime | None = None
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._workers = {name: WorkerRuntime(name=name) for name in WORKER_NAMES}
        self._state = "stopped"
        self._ticker_only = False
        self._session: MonitoringSession | None = None
        self._stopping: set[str] = set()
        self._last_error: str | None = None

    def _default_worker_runners(self) -> dict[str, WorkerRunner]:
        return {
            "kline_ingestion": self._run_ingestion,
            "feature_processing": self._run_features,
            "anomaly_detection": self._run_detection,
            "live_price_ticker": self._run_ticker,
        }

    async def _load_high_water_marks(self) -> tuple[datetime | None, datetime | None]:
        async with self.session_factory() as session:
            candle_time = await session.scalar(
                select(func.max(Candle.open_time)).where(
                    Candle.exchange == "binance",
                    Candle.market_type == "spot",
                    Candle.symbol == self.symbol,
                    Candle.interval == "1m",
                )
            )
            feature_time = await session.scalar(
                select(func.max(MarketFeatureRecord.feature_time)).where(
                    MarketFeatureRecord.exchange == "binance",
                    MarketFeatureRecord.market_type == "spot",
                    MarketFeatureRecord.symbol == self.symbol,
                )
            )
        return candle_time, feature_time

    def _selected(self, worker: str | None) -> tuple[str, ...]:
        if worker is None:
            return tuple(WORKER_NAMES)
        if worker not in WORKER_NAMES:
            raise ValueError("Unknown monitoring worker.")
        return (worker,)

    def _live(self) -> set[str]:
        return {name for name, task in self._tasks.items() if not task.done()}

    async def start(self, worker: str | None = None) -> dict[str, Any]:
        """Start only missing workers, preserving running workers' boundaries."""
        async with self._lock:
            live = self._live()
            names = [name for name in self._selected(worker) if name not in live]
            if not names or self._stopping.intersection(live):
                raise MonitoringAlreadyRunning("Workers already active or stopping.")
            if not live:
                self._state = "starting"
            try:
                started_at = self.clock()
                if started_at.tzinfo is None or started_at.utcoffset() is None:
                    raise ValueError("Monitoring clock must return an aware timestamp.")
                started_at = started_at.astimezone(UTC)
                ticker_only = names == ["live_price_ticker"]
                latest_candle = latest_feature = None
                if not ticker_only:
                    latest_candle, latest_feature = await run_with_bounded_retries(
                        self.boundary_loader,
                        max_retries=self.boundary_max_retries,
                        retryable=is_transient_failure,
                        backoff_seconds=self.boundary_retry_backoff_seconds,
                    )

                first_candle = ceil_to_minute(started_at)
                if latest_candle is not None:
                    if (
                        latest_candle.tzinfo is None
                        or latest_candle.utcoffset() is None
                    ):
                        raise ValueError(
                            "Stored candle timestamp must be timezone-aware."
                        )
                    first_candle = max(
                        first_candle,
                        latest_candle.astimezone(UTC) + timedelta(minutes=1),
                    )

                first_feature = first_candle + timedelta(minutes=1)
                if latest_feature is not None:
                    if (
                        latest_feature.tzinfo is None
                        or latest_feature.utcoffset() is None
                    ):
                        raise ValueError(
                            "Stored feature timestamp must be timezone-aware."
                        )
                    first_feature = max(
                        first_feature,
                        latest_feature.astimezone(UTC) + timedelta(microseconds=1),
                    )

                session = MonitoringSession(
                    session_id=uuid4().hex,
                    started_at=started_at,
                    first_live_candle_open_time=first_candle,
                    first_live_feature_time=first_feature,
                )
                if not ticker_only or not live:
                    self._session = session
                    self._ticker_only = ticker_only
            except Exception as exc:
                if not self._live():
                    self._state = "failed"
                self._last_error = f"Session initialization failed: {exc}"
                raise

            self._last_error = None
            self._state = "running"
            for name in names:
                self._stopping.discard(name)
                self._workers[name] = WorkerRuntime(
                    name=name, status="starting", session_id=session.session_id
                )
                self._tasks[name] = asyncio.create_task(
                    self._run_worker(name, self.worker_runners[name], session),
                    name=f"pulserisk:{name}",
                )
            return self.status()

    async def stop(self, worker: str | None = None) -> dict[str, Any]:
        """Serialize cancellation and restart so two copies cannot overlap."""
        async with self._lock:
            names = self._selected(worker)
            live = self._live()
            if not live.difference(names):
                self._state = "stopping"
            tasks = []
            for name in names:
                if name in live:
                    self._stopping.add(name)
                    self._workers[name].status = "stopping"
                    task = self._tasks[name]
                    tasks.append(task)
                    task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            for name in names:
                self._stopping.discard(name)
                self._tasks.pop(name, None)
                runtime = self._workers[name]
                if runtime.status != "failed":
                    runtime.status = "stopped"
                if name in live and runtime.finished_at is None:
                    runtime.finished_at = self.clock().astimezone(UTC)
            self._state = "running" if self._live() else "stopped"
            return self.status()

    def status(self) -> dict[str, Any]:
        session = self._session
        return {
            "state": self._state,
            "active_count": len(self._live()),
            "active": self._state in {"starting", "running", "stopping"},
            "symbol": self.symbol,
            "session_id": session.session_id if session else None,
            "session_started_at": session.started_at if session else None,
            "first_live_candle_open_time": (
                session.first_live_candle_open_time
                if session and not self._ticker_only else None
            ),
            "first_live_feature_time": (
                session.first_live_feature_time
                if session and not self._ticker_only else None
            ),
            "last_error": self._last_error,
            "workers": {name: asdict(worker) for name, worker in self._workers.items()},
        }

    def _touch(self, name: str) -> None:
        self._workers[name].last_heartbeat = self.clock().astimezone(UTC)

    async def _run_worker(
        self, name: str, runner: WorkerRunner, session: MonitoringSession
    ) -> None:
        worker = self._workers[name]
        worker.status = "running"
        worker.started_at = self.clock().astimezone(UTC)
        self._touch(name)
        try:
            await runner(session)
            if name not in self._stopping:
                raise RuntimeError("Worker exited unexpectedly.")
        except asyncio.CancelledError:
            if name in self._stopping:
                worker.status = "stopped"
            else:
                worker.status = "failed"
                worker.last_error = "Worker was cancelled unexpectedly."
                await self._fail_session(name, worker.last_error)
            worker.finished_at = self.clock().astimezone(UTC)
            raise
        except Exception as exc:
            worker.status = "failed"
            worker.last_error = f"{type(exc).__name__}: {exc}"
            worker.finished_at = self.clock().astimezone(UTC)
            logger.exception("PulseRisk monitoring worker %s failed", name)
            await self._fail_session(name, worker.last_error)
        else:
            worker.status = "stopped"
            worker.finished_at = self.clock().astimezone(UTC)

    async def _fail_session(self, name: str, message: str) -> None:
        # Preserve fail-together behavior for workers launched as one batch.
        session_id = self._workers[name].session_id
        self._last_error = f"{name}: {message}"
        for other in self._live() - {name}:
            if self._workers[other].session_id == session_id:
                self._stopping.add(other)
                self._tasks[other].cancel()
                sibling = self._workers[other]
                if sibling.started_at is None:
                    # A task cancelled before its first step never runs its handler.
                    sibling.status = "stopped"
                    sibling.finished_at = self.clock().astimezone(UTC)
                else:
                    sibling.status = "stopping"
        remaining = self._live() - self._stopping - {name}
        self._state = "running" if remaining else "failed"

    async def _run_ticker(self, session: MonitoringSession) -> None:
        try:
            await run_live_price_feed(
                BinanceTickerStream(self.symbol),
                self.price_cache,
                on_observation=lambda: self._touch("live_price_ticker"),
            )
        finally:
            # Stop must immediately invalidate the live quote, even within its TTL.
            self.price_cache.clear()

    async def _warm_context(self, ingestor, boundary: datetime) -> None:
        worker = self._workers["kline_ingestion"]
        worker.context_status = "Waiting for the preceding minute to close"
        delay = (boundary - self.clock()).total_seconds()
        await asyncio.sleep(max(0, delay + 2))
        for attempt in range(3):
            if attempt:
                await asyncio.sleep(5 * attempt)
            worker.context_status = "Checking the previous 60 minutes"
            try:
                async with asyncio.timeout(25):
                    missing = await ingestor.backfill_feature_context(boundary)
                if not missing:
                    worker.context_status = "Ready · 60 preceding minutes available"
                    # Extend only closed-candle context, never the live feature floor.
                    try:
                        async with asyncio.timeout(25):
                            await ingestor.backfill_feature_context(
                                boundary, minutes=480
                            )
                    except Exception:
                        logger.warning("Extended trend context unavailable")
                    return
                worker.context_status = f"Missing {missing} startup minutes"
            except Exception as exc:
                logger.warning("Candle context unavailable (%s)", type(exc).__name__)
                worker.context_status = "Startup history unavailable"
        worker.context_status += " · waiting for consecutive live candles"

    async def _run_ingestion(self, session: MonitoringSession) -> None:
        from pulserisk.ingestion.kline_service import BinanceKlineIngestor
        from pulserisk.ingestion.klines import BinanceKlineStream

        ingestor = BinanceKlineIngestor(
            stream=BinanceKlineStream(self.symbol),
            session_factory=self.session_factory,
        )
        # A feature worker may predate this ingestion restart. Drain any
        # in-flight feature read before making historical context visible.
        async with self._feature_lock:
            self._live_floor = session.first_live_candle_open_time
        warmup = asyncio.create_task(
            self._warm_context(ingestor, session.first_live_candle_open_time),
            name="pulserisk:candle-context",
        )
        try:
            await ingestor.run(
                limit=None,
                startup_backfill=False,
                session_started_at=session.started_at,
                first_live_candle_open_time=session.first_live_candle_open_time,
                on_observation=lambda: self._touch("kline_ingestion"),
            )
        finally:
            warmup.cancel()
            await asyncio.gather(warmup, return_exceptions=True)

    async def _run_features(self, session: MonitoringSession) -> None:
        from pulserisk.features.processor import MarketFeatureProcessor
        from pulserisk.trends.service import process_trends

        next_sync = 0
        loop = asyncio.get_running_loop()
        processor = MarketFeatureProcessor(session_factory=self.session_factory)
        cursor = session.first_live_feature_time - timedelta(microseconds=1)
        while True:
            async with self._feature_lock:
                floor = session.first_live_candle_open_time
                if self._live_floor:
                    floor = max(floor, self._live_floor)
                cursor = max(cursor, floor + timedelta(minutes=1, microseconds=-1))
                features = await processor.process_pending(
                    self.symbol,
                    min_candle_open_time=floor,
                    after_feature_time=cursor,
                )
            if features:
                cursor = features[-1].feature_time
            if features or loop.time() >= next_sync:
                try:
                    async with self.session_factory() as db, db.begin():
                        await process_trends(
                            db, self.symbol, floor + timedelta(minutes=1)
                        )
                except Exception:
                    logger.exception("Trend update failed. Will retry independently.")
                next_sync = loop.time() + 10
            self._touch("feature_processing")
            await asyncio.sleep(self.poll_interval)

    async def _run_detection(self, session: MonitoringSession) -> None:
        from pulserisk.detection.incident_service import (
            refresh_market_incident_outcomes,
        )
        from pulserisk.detection.processor import MarketAnomalyProcessor

        processor = MarketAnomalyProcessor(session_factory=self.session_factory)
        cursor = session.first_live_feature_time - timedelta(microseconds=1)
        while True:
            query = (
                select(MarketFeatureRecord)
                .where(
                    MarketFeatureRecord.exchange == "binance",
                    MarketFeatureRecord.market_type == "spot",
                    MarketFeatureRecord.symbol == self.symbol,
                    MarketFeatureRecord.feature_time >= session.first_live_feature_time,
                    MarketFeatureRecord.feature_time > cursor,
                )
                .order_by(MarketFeatureRecord.feature_time.asc())
                .limit(500)
            )
            async with self.session_factory() as db:
                rows = list((await db.scalars(query)).all())
                batch = [processor._to_market_features(row) for row in rows]

            for feature in batch:
                await processor.process_features(
                    feature, baseline_before=session.started_at
                )
                cursor = feature.feature_time
                self._touch("anomaly_detection")

            async with self.session_factory() as db:
                async with db.begin():
                    await refresh_market_incident_outcomes(db, self.symbol)
            self._touch("anomaly_detection")
            await asyncio.sleep(self.poll_interval)
