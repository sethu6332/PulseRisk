import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pulserisk.ingestion.klines import (
    BinanceKlineStream,
    InvalidKlineMessage,
    parse_kline_message,
)
from pulserisk.market.history import BinanceCandleHistory
from pulserisk.market.processor import CandleProcessor
from pulserisk.storage.database import SessionFactory
from pulserisk.storage.models import Candle

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class KlineIngestionSummary:
    historical_candles: int
    stream_messages: int
    persisted_updates: int
    finalized_updates: int
    invalid_messages: int


class BinanceKlineIngestor:
    """Backfill and continuously persist Binance 1m Kline events."""

    def __init__(
        self,
        stream: BinanceKlineStream,
        session_factory: async_sessionmaker[AsyncSession] = SessionFactory,
        history_client: BinanceCandleHistory | None = None,
        candle_processor: CandleProcessor | None = None,
    ) -> None:
        self.stream = stream
        self.session_factory = session_factory
        self.history_client = history_client or BinanceCandleHistory()
        self.candle_processor = candle_processor or CandleProcessor(session_factory)
        self._last_live_candle_open_time: datetime | None = None

    async def _latest_stored_minute(self) -> datetime | None:
        statement = (
            select(Candle.open_time)
            .where(
                Candle.exchange == "binance",
                Candle.market_type == "spot",
                Candle.symbol == self.stream.symbol,
                Candle.interval == "1m",
            )
            .order_by(Candle.open_time.desc())
            .limit(1)
        )

        async with self.session_factory() as session:
            return await session.scalar(statement)

    async def backfill(
        self,
        backfill_days: int = 7,
        *,
        now: datetime | None = None,
    ) -> int:
        """Backfill a rolling recovery window and catch up after long outages.

        Re-fetching the recent window repairs holes anywhere in the most recent
        ``backfill_days`` as well as the latest provisional minute. If stored
        history is older than that window, resume from the latest stored minute
        so an extended ingestion outage is caught up without skipping forward.
        """
        if isinstance(backfill_days, bool) or not 1 <= backfill_days <= 365:
            raise ValueError("backfill_days must be between 1 and 365.")

        current_time = now or datetime.now(UTC)
        if current_time.tzinfo is None:
            raise ValueError("Backfill end time must be timezone-aware.")

        current_utc = current_time.astimezone(UTC)
        recovery_start = current_utc.replace(second=0, microsecond=0) - timedelta(
            days=backfill_days
        )
        latest_open = await self._latest_stored_minute()
        if latest_open is not None:
            if latest_open.tzinfo is None:
                raise ValueError("Stored candle timestamp must be timezone-aware.")
            latest_utc = latest_open.astimezone(UTC)
            if latest_utc > current_utc:
                logger.warning("Stored Kline timestamp is ahead of the current time.")
                return 0
            start_time = min(latest_utc, recovery_start)
        else:
            start_time = recovery_start

        start_ms = int(start_time.timestamp() * 1000)
        end_ms = int(current_utc.timestamp() * 1000)

        total = 0
        async for batch in self.history_client.iter_candles(
            self.stream.symbol,
            "1m",
            start_ms,
            end_ms,
        ):
            if batch:
                await self.candle_processor.process_minute_candles(batch)
                total += len(batch)

        logger.info(
            "Kline backfill completed for %s: %s candles",
            self.stream.symbol,
            total,
        )
        return total

    async def backfill_feature_context(
        self, boundary: datetime, *, minutes: int = 60
    ) -> int:
        """Fill only missing closed minutes before the first live candle."""
        if boundary.tzinfo is None or boundary.second or boundary.microsecond:
            raise ValueError("Expected an aware minute boundary.")
        boundary = boundary.astimezone(UTC)
        if boundary > datetime.now(UTC):
            raise ValueError("The preceding minute has not closed.")
        start = boundary - timedelta(minutes=minutes)
        expected = {start + timedelta(minutes=i) for i in range(minutes)}
        statement = select(Candle.open_time).where(
            Candle.symbol == self.stream.symbol,
            Candle.market_type == "spot",
            Candle.exchange == "binance",
            Candle.interval == "1m",
            Candle.is_finalized.is_(True),
            Candle.open_time >= start,
            Candle.open_time < boundary,
        )
        async with self.session_factory() as db:
            missing = expected.difference((await db.scalars(statement)).all())
        if not missing:
            return 0

        # Binance endTime is inclusive. Never include the first live minute.
        end = max(missing) + timedelta(minutes=1)
        received = {}
        async for batch in self.history_client.iter_candles(
            self.stream.symbol, "1m",
            int(min(missing).timestamp() * 1000),
            int(end.timestamp() * 1000) - 1,
        ):
            for candle in batch:
                if (
                    candle.open_time in missing
                    and candle.symbol == self.stream.symbol
                    and candle.interval == "1m"
                    and candle.exchange == "binance"
                    and candle.market_type == "spot"
                    and candle.is_finalized
                    and candle.close_time < boundary
                ):
                    received[candle.open_time] = candle
        if received:
            await self.candle_processor.process_minute_candles(
                [received[t] for t in sorted(received)]
            )
        return len(missing) - len(received)

    async def recover_live_gap(
        self,
        *,
        first_live_candle_open_time: datetime,
    ) -> int:
        """Recover candles missed after this ingestor's first live event only."""
        last_open = self._last_live_candle_open_time
        # Recover from the session boundary even if the socket disconnected
        # before its first Kline event; never cross into prior-session time.
        start_time = max(
            (last_open or first_live_candle_open_time).astimezone(UTC),
            first_live_candle_open_time.astimezone(UTC),
        )
        end_time = datetime.now(UTC)
        if start_time > end_time:
            return 0

        recovered = 0
        async for batch in self.history_client.iter_candles(
            self.stream.symbol,
            "1m",
            int(start_time.timestamp() * 1000),
            int(end_time.timestamp() * 1000),
        ):
            active_batch = [
                candle for candle in batch
                if candle.open_time >= first_live_candle_open_time
            ]
            if not active_batch:
                continue
            await self.candle_processor.process_minute_candles(active_batch)
            recovered += len(active_batch)
            newest = active_batch[-1].open_time
            if (
                self._last_live_candle_open_time is None
                or newest > self._last_live_candle_open_time
            ):
                self._last_live_candle_open_time = newest

        logger.info(
            "Recovered %s Kline candles after an in-session WebSocket reconnect.",
            recovered,
        )
        return recovered

    async def run(
        self,
        limit: int | None = None,
        backfill_days: int = 7,
        *,
        startup_backfill: bool = True,
        session_started_at: datetime | None = None,
        first_live_candle_open_time: datetime | None = None,
        on_observation: Callable[[], None] | None = None,
    ) -> KlineIngestionSummary:
        if limit is not None and limit < 1:
            raise ValueError("Message limit must be positive.")

        if session_started_at is not None:
            if (
                session_started_at.tzinfo is None
                or session_started_at.utcoffset() is None
            ):
                raise ValueError("Monitoring session start must be timezone-aware.")
            session_started_at = session_started_at.astimezone(UTC)
            if first_live_candle_open_time is None:
                first_live_candle_open_time = session_started_at.replace(
                    second=0, microsecond=0
                )
                if session_started_at.second or session_started_at.microsecond:
                    first_live_candle_open_time += timedelta(minutes=1)
            elif (
                first_live_candle_open_time.tzinfo is None
                or first_live_candle_open_time.utcoffset() is None
            ):
                raise ValueError("First live candle time must be timezone-aware.")
            else:
                first_live_candle_open_time = first_live_candle_open_time.astimezone(
                    UTC
                )

        self._last_live_candle_open_time = None
        historical_candles = (
            await self.backfill(backfill_days=backfill_days)
            if startup_backfill
            else 0
        )
        stream_messages = 0
        persisted_updates = 0
        finalized_updates = 0
        invalid_messages = 0
        first_connection = True

        async def on_connect() -> None:
            nonlocal first_connection
            if first_connection:
                first_connection = False
                if on_observation is not None:
                    on_observation()
                return
            if first_live_candle_open_time is not None:
                await self.recover_live_gap(
                    first_live_candle_open_time=first_live_candle_open_time
                )
            if on_observation is not None:
                on_observation()

        if session_started_at is not None:
            message_stream = self.stream.messages(
                limit=limit,
                on_connect=on_connect,
            )
        else:
            message_stream = self.stream.messages(limit=limit)

        async for raw_message in message_stream:
            stream_messages += 1
            try:
                candle = parse_kline_message(raw_message)
            except InvalidKlineMessage as exc:
                invalid_messages += 1
                logger.warning("Rejected Binance Kline event: %s", exc)
                continue

            # Ignore a candle already in progress when this session began.
            if (
                first_live_candle_open_time is not None
                and candle.open_time < first_live_candle_open_time
            ):
                continue

            await self.candle_processor.process_minute_candle(candle)
            persisted_updates += 1
            finalized_updates += int(candle.is_finalized)
            if (
                self._last_live_candle_open_time is None
                or candle.open_time > self._last_live_candle_open_time
            ):
                self._last_live_candle_open_time = candle.open_time
            if on_observation is not None:
                on_observation()

        summary = KlineIngestionSummary(
            historical_candles=historical_candles,
            stream_messages=stream_messages,
            persisted_updates=persisted_updates,
            finalized_updates=finalized_updates,
            invalid_messages=invalid_messages,
        )
        logger.info("Kline ingestion completed: %s", summary)
        return summary
