import logging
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

    async def run(
        self,
        limit: int | None = None,
        backfill_days: int = 7,
    ) -> KlineIngestionSummary:
        if limit is not None and limit < 1:
            raise ValueError("Message limit must be positive.")

        historical_candles = await self.backfill(backfill_days=backfill_days)
        stream_messages = 0
        persisted_updates = 0
        finalized_updates = 0
        invalid_messages = 0

        async for raw_message in self.stream.messages(limit=limit):
            stream_messages += 1
            try:
                candle = parse_kline_message(raw_message)
            except InvalidKlineMessage as exc:
                invalid_messages += 1
                logger.warning("Rejected Binance Kline event: %s", exc)
                continue

            await self.candle_processor.process_minute_candle(candle)
            persisted_updates += 1
            finalized_updates += int(candle.is_finalized)

        summary = KlineIngestionSummary(
            historical_candles=historical_candles,
            stream_messages=stream_messages,
            persisted_updates=persisted_updates,
            finalized_updates=finalized_updates,
            invalid_messages=invalid_messages,
        )
        logger.info("Kline ingestion completed: %s", summary)
        return summary
