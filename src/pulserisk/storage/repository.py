from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.schemas.market import BinanceSpotTrade
from pulserisk.storage.models import RawTrade

UNIQUE_CONSTRAINT = (
    "uq_raw_trades_exchange_market_symbol_trade"
)


def _trade_values(
    trade: BinanceSpotTrade,
    raw_payload: dict[str, Any],
) -> dict[str, Any]:
    """Convert a validated trade into database column values."""

    return {
        "exchange": trade.exchange,
        "market_type": trade.market_type,
        "symbol": trade.symbol,
        "trade_id": trade.trade_id,
        "event_type": trade.event_type,
        "event_time": trade.event_time,
        "trade_time": trade.trade_time,
        "price": trade.price,
        "quantity": trade.quantity,
        "quote_quantity": trade.quote_quantity,
        "buyer_is_maker": trade.buyer_is_maker,
        "aggressor_side": trade.aggressor_side,
        "raw_payload": raw_payload,
    }


async def insert_trade(
    session: AsyncSession,
    trade: BinanceSpotTrade,
    raw_payload: dict[str, Any],
) -> bool:
    """
    Insert a single trade.

    Returns True if inserted, False if it already exists.

    Transaction commits are controlled by the caller.
    """

    statement = (
        insert(RawTrade)
        .values(**_trade_values(trade, raw_payload))
        .on_conflict_do_nothing(
            constraint=UNIQUE_CONSTRAINT
        )
        .returning(RawTrade.id)
    )

    result = await session.execute(statement)

    return result.scalar_one_or_none() is not None


async def insert_trades(
    session: AsyncSession,
    trades: Sequence[
        tuple[BinanceSpotTrade, dict[str, Any]]
    ],
) -> int:
    """Insert multiple trades and return the number inserted."""

    if not trades:
        return 0

    records = [
        _trade_values(trade, raw_payload)
        for trade, raw_payload in trades
    ]

    statement = (
        insert(RawTrade)
        .values(records)
        .on_conflict_do_nothing(
            constraint=UNIQUE_CONSTRAINT
        )
        .returning(RawTrade.id)
    )

    result = await session.execute(statement)

    return len(result.scalars().all())


async def get_trade(
    session: AsyncSession,
    symbol: str,
    trade_id: int,
    exchange: str = "binance",
    market_type: str = "spot",
) -> RawTrade | None:
    """Retrieve a trade using its exchange identifier."""

    statement = select(RawTrade).where(
        RawTrade.exchange == exchange,
        RawTrade.market_type == market_type,
        RawTrade.symbol == symbol.upper(),
        RawTrade.trade_id == trade_id,
    )

    return await session.scalar(statement)


async def get_recent_trades(
    session: AsyncSession,
    symbol: str,
    limit: int = 100,
) -> list[RawTrade]:
    """Retrieve recent trades ordered by execution time."""

    if not 1 <= limit <= 1000:
        raise ValueError("Limit must be between 1 and 1000.")

    statement = (
        select(RawTrade)
        .where(RawTrade.symbol == symbol.upper())
        .order_by(
            RawTrade.trade_time.desc(),
            RawTrade.trade_id.desc(),
        )
        .limit(limit)
    )

    result = await session.scalars(statement)

    return list(result.all())



async def get_latest_trade_id(
    session: AsyncSession,
    symbol: str,
) -> int | None:
    """Return the highest stored trade ID for a symbol."""

    statement = select(func.max(RawTrade.trade_id)).where(
        RawTrade.exchange == "binance",
        RawTrade.market_type == "spot",
        RawTrade.symbol == symbol.upper(),
    )

    return await session.scalar(statement)
