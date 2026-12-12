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

from pulserisk.storage.database import SessionFactory
from pulserisk.evaluation.reliability import (
    is_transient_failure,
    run_with_bounded_retries,
)
from pulserisk.storage.models import Candle, MarketFeatureRecord

logger = logging.getLogger(__name__)
WORKER_NAMES = ("kline_ingestion", "feature_processing", "anomaly_detection")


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
    started_at: datetime | None = None
    last_heartbeat: datetime | None = None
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
    """Own ingestion, feature, and detection workers for one API process.

    Each Start creates fresh candle/feature high-water marks. Startup never
    performs REST history backfill; recovery is limited to reconnects handled
    by the ingestor instance for this session.
    """

    def __init__(
        self,
        *,
        symbol: str = "BTCUSDT",
        session_factory: async_sessionmaker[AsyncSession] = SessionFactory,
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
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._workers = {name: WorkerRuntime(name=name) for name in WORKER_NAMES}
        self._state = "stopped"
        self._session: MonitoringSession | None = None
        self._stop_requested = False
        self._last_error: str | None = None

    def _default_worker_runners(self) -> dict[str, WorkerRunner]:
        return {
            "kline_ingestion": self._run_ingestion,
            "feature_processing": self._run_features,
            "anomaly_detection": self._run_detection,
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

    async def start(self) -> dict[str, Any]:
        async with self._lock:
            if self._state in {"starting", "running", "stopping"}:
                raise MonitoringAlreadyRunning("Monitoring is already active.")
            if any(not task.done() for task in self._tasks.values()):
                raise MonitoringAlreadyRunning("Previous workers are still stopping.")

            self._state = "starting"
            self._stop_requested = False
            try:
                started_at = self.clock()
                if started_at.tzinfo is None or started_at.utcoffset() is None:
                    raise ValueError("Monitoring clock must return an aware timestamp.")
                started_at = started_at.astimezone(UTC)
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
                self._session = session
            except Exception as exc:
                self._state = "failed"
                self._last_error = f"Session initialization failed: {exc}"
                raise

            self._last_error = None
            self._workers = {
                name: WorkerRuntime(name=name, status="starting")
                for name in WORKER_NAMES
            }
            self._state = "running"
            self._tasks = {
                name: asyncio.create_task(
                    self._run_worker(name, runner, session),
                    name=f"pulserisk:{name}",
                )
                for name, runner in self.worker_runners.items()
            }
            return self.status()

    async def stop(self) -> dict[str, Any]:
        async with self._lock:
            if self._state == "stopped" and not any(
                not task.done() for task in self._tasks.values()
            ):
                return self.status()
            self._stop_requested = True
            self._state = "stopping"
            tasks = list(self._tasks.values())
            for task in tasks:
                if not task.done():
                    task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        async with self._lock:
            for worker in self._workers.values():
                if worker.status != "failed":
                    worker.status = "stopped"
                if worker.finished_at is None:
                    worker.finished_at = self.clock().astimezone(UTC)
            self._state = "stopped"
            return self.status()

    def status(self) -> dict[str, Any]:
        session = self._session
        return {
            "state": self._state,
            "active": self._state in {"starting", "running", "stopping"},
            "symbol": self.symbol,
            "session_id": session.session_id if session else None,
            "session_started_at": session.started_at if session else None,
            "first_live_candle_open_time": (
                session.first_live_candle_open_time if session else None
            ),
            "first_live_feature_time": (
                session.first_live_feature_time if session else None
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
            if not self._stop_requested and self._state != "failed":
                raise RuntimeError("Worker exited unexpectedly.")
        except asyncio.CancelledError:
            if self._stop_requested or self._state == "failed":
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
        self._state = "failed"
        self._last_error = f"{name}: {message}"
        self._stop_requested = False
        current = asyncio.current_task()
        for task in self._tasks.values():
            if task is not current and not task.done():
                task.cancel()

    async def _run_ingestion(self, session: MonitoringSession) -> None:
        from pulserisk.ingestion.kline_service import BinanceKlineIngestor
        from pulserisk.ingestion.klines import BinanceKlineStream

        ingestor = BinanceKlineIngestor(
            stream=BinanceKlineStream(self.symbol),
            session_factory=self.session_factory,
        )
        await ingestor.run(
            limit=None,
            startup_backfill=False,
            session_started_at=session.started_at,
            first_live_candle_open_time=session.first_live_candle_open_time,
            on_observation=lambda: self._touch("kline_ingestion"),
        )

    async def _run_features(self, session: MonitoringSession) -> None:
        from pulserisk.features.processor import MarketFeatureProcessor

        processor = MarketFeatureProcessor(session_factory=self.session_factory)
        cursor = session.first_live_feature_time - timedelta(microseconds=1)
        while True:
            features = await processor.process_pending(
                self.symbol,
                min_candle_open_time=session.first_live_candle_open_time,
                after_feature_time=cursor,
            )
            if features:
                cursor = features[-1].feature_time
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
