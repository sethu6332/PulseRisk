from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pulserisk.ingestion.history import (
    BinanceHistoricalTradeClient,
    historical_trade_to_event,
)
from pulserisk.storage.database import SessionFactory
from pulserisk.storage.repository import (
    get_latest_trade_id,
    insert_trades,
)


@dataclass(frozen=True)
class RecoverySummary:
    requested_from_id: int
    requested_to_id: int
    fetched_trades: int
    inserted_trades: int
    duplicate_trades: int
    trade_times: tuple[datetime, ...]


def missing_trade_range(
    last_trade_id: int | None,
    current_trade_id: int,
) -> tuple[int, int] | None:
    """Identify missing sequential exchange trade IDs."""

    if last_trade_id is None:
        return None

    if current_trade_id <= last_trade_id + 1:
        return None

    return last_trade_id + 1, current_trade_id - 1


class BinanceTradeRecovery:
    """Recover missing Binance trades and persist them."""

    def __init__(
        self,
        client: BinanceHistoricalTradeClient | None = None,
        session_factory: async_sessionmaker[AsyncSession] = SessionFactory,
        page_size: int = 1000,
    ) -> None:
        if not 1 <= page_size <= 1000:
            raise ValueError("Page size must be between 1 and 1000.")

        self.client = client or BinanceHistoricalTradeClient()
        self.session_factory = session_factory
        self.page_size = page_size

    async def latest_stored_trade_id(self, symbol: str) -> int | None:
        async with self.session_factory() as session:
            return await get_latest_trade_id(session, symbol)

    async def recover_gap(
        self,
        symbol: str,
        from_id: int,
        to_id: int,
    ) -> RecoverySummary:
        if (
            isinstance(from_id, bool)
            or isinstance(to_id, bool)
            or not isinstance(from_id, int)
            or not isinstance(to_id, int)
            or from_id < 0
            or to_id < from_id
        ):
            raise ValueError("Invalid recovery trade ID range.")

        fetched = 0
        inserted = 0
        trade_times: list[datetime] = []

        async for page in self.client.iter_pages(
            symbol,
            from_id=from_id,
            limit=self.page_size,
        ):
            records = [
                record
                for record in page
                if from_id <= record["id"] <= to_id
            ]

            if records:
                batch = [
                    historical_trade_to_event(symbol, record)
                    for record in records
                ]

                trade_times.extend(
                    trade.trade_time for trade, _ in batch
                )

                async with self.session_factory() as session:
                    async with session.begin():
                        inserted += await insert_trades(session, batch)

                fetched += len(batch)

            if page[-1]["id"] >= to_id:
                break

            if len(page) < self.page_size:
                break

        return RecoverySummary(
            requested_from_id=from_id,
            requested_to_id=to_id,
            fetched_trades=fetched,
            inserted_trades=inserted,
            duplicate_trades=fetched - inserted,
            trade_times=tuple(trade_times),
        )
