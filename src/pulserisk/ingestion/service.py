import logging
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pulserisk.ingestion.binance import BinanceTradeStream
from pulserisk.ingestion.parser import (
    InvalidTradeMessage,
    parse_trade_message,
)
from pulserisk.ingestion.recovery import (
    BinanceTradeRecovery,
    missing_trade_range,
)
from pulserisk.market.candles import _floor_time
from pulserisk.market.processor import CandleProcessor
from pulserisk.storage.database import SessionFactory
from pulserisk.storage.repository import insert_trades

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IngestionSummary:
    messages_received: int
    valid_trades: int
    invalid_messages: int
    inserted_trades: int
    duplicate_trades: int
    recovered_trades: int
    recovered_inserted: int


class BinanceTradeIngestor:
    """Receive, recover, persist and aggregate Binance trades."""

    def __init__(
        self,
        stream: BinanceTradeStream,
        session_factory: async_sessionmaker[AsyncSession] = SessionFactory,
        batch_size: int = 50,
    ) -> None:
        if batch_size < 1:
            raise ValueError("Batch size must be positive.")

        self.stream = stream
        self.session_factory = session_factory
        self.batch_size = batch_size

        self.recovery = BinanceTradeRecovery(
            session_factory=session_factory
        )

        self.candle_processor = CandleProcessor(session_factory)

    async def _persist_batch(self, batch: list) -> int:
        async with self.session_factory() as session:
            async with session.begin():
                inserted = await insert_trades(session, batch)

        minute_starts = {
            _floor_time(trade.trade_time, "1m")
            for trade, _ in batch
        }

        if minute_starts:
            minute_starts.add(
                max(minute_starts) - timedelta(minutes=1)
            )

        for minute in sorted(minute_starts):
            counts = await self.candle_processor.process_minute(
                self.stream.symbol,
                minute,
            )
            logger.info("Candle processing: %s", counts)

        return inserted

    async def run(
        self,
        limit: int | None = None,
    ) -> IngestionSummary:
        if limit is not None and limit < 1:
            raise ValueError("Message limit must be positive.")

        batch = []

        messages_received = 0
        valid_trades = 0
        invalid_messages = 0
        inserted_trades = 0
        duplicate_trades = 0
        recovered_trades = 0
        recovered_inserted = 0

        # A new ingestor instance represents a new monitoring session.
        # The first live trade establishes the session baseline. Do not
        # recover trades accumulated while PulseRisk was stopped.
        last_trade_id: int | None = None

        logger.info(
            "Starting live ingestion; first received trade will "
            "establish the session baseline."
        )

        async for raw_message in self.stream.messages(limit=limit):
            messages_received += 1

            try:
                trade, raw_payload = parse_trade_message(raw_message)
            except InvalidTradeMessage as exc:
                invalid_messages += 1
                logger.warning("Rejected market event: %s", exc)
                continue

            valid_trades += 1

            gap = missing_trade_range(
                last_trade_id,
                trade.trade_id,
            )

            if gap is not None:
                # Persist earlier WebSocket trades before recovery.
                if batch:
                    inserted = await self._persist_batch(batch)
                    inserted_trades += inserted
                    duplicate_trades += len(batch) - inserted
                    batch.clear()

                from_id, to_id = gap

                logger.warning(
                    "Trade gap detected: %s to %s",
                    from_id,
                    to_id,
                )

                recovery = await self.recovery.recover_gap(
                    self.stream.symbol,
                    from_id,
                    to_id,
                )

                expected = to_id - from_id + 1

                if recovery.fetched_trades != expected:
                    raise RuntimeError(
                        "Incomplete historical recovery: "
                        f"expected {expected}, "
                        f"received {recovery.fetched_trades}."
                    )

                recovered_trades += recovery.fetched_trades
                recovered_inserted += recovery.inserted_trades

                # Rebuild candles affected by historical trades.
                recovered_minutes = {
                    _floor_time(timestamp, "1m")
                    for timestamp in recovery.trade_times
                }

                for minute in sorted(recovered_minutes):
                    counts = await self.candle_processor.process_minute(
                        self.stream.symbol,
                        minute,
                    )
                    logger.info("Recovered candle processing: %s", counts)

            batch.append((trade, raw_payload))

            if last_trade_id is None or trade.trade_id > last_trade_id:
                last_trade_id = trade.trade_id

            if len(batch) >= self.batch_size:
                inserted = await self._persist_batch(batch)
                inserted_trades += inserted
                duplicate_trades += len(batch) - inserted
                batch.clear()

        if batch:
            inserted = await self._persist_batch(batch)
            inserted_trades += inserted
            duplicate_trades += len(batch) - inserted

        summary = IngestionSummary(
            messages_received=messages_received,
            valid_trades=valid_trades,
            invalid_messages=invalid_messages,
            inserted_trades=inserted_trades,
            duplicate_trades=duplicate_trades,
            recovered_trades=recovered_trades,
            recovered_inserted=recovered_inserted,
        )

        logger.info("Ingestion completed: %s", summary)

        return summary
