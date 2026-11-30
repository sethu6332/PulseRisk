from collections.abc import Sequence
from dataclasses import asdict

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.market.candles import CandleSnapshot
from pulserisk.storage.models import Candle

UNIQUE_CONSTRAINT = "uq_candles_market_interval_open_time"


async def upsert_candle(
    session: AsyncSession,
    candle: CandleSnapshot,
) -> bool:
    """Insert or update a candle without downgrading finalized data."""

    return await upsert_candles(session, [candle]) == 1


async def upsert_candles(
    session: AsyncSession,
    candles: Sequence[CandleSnapshot],
) -> int:
    """Insert or update multiple candles in one statement."""

    if not candles:
        return 0

    records = [asdict(candle) for candle in candles]

    keys = [
        (
            item["exchange"],
            item["market_type"],
            item["symbol"],
            item["interval"],
            item["open_time"],
        )
        for item in records
    ]

    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate candle keys in the same batch.")

    statement = insert(Candle).values(records)
    excluded = statement.excluded

    statement = statement.on_conflict_do_update(
        constraint=UNIQUE_CONSTRAINT,
        set_={
            "close_time": excluded.close_time,
            "open": excluded.open,
            "high": excluded.high,
            "low": excluded.low,
            "close": excluded.close,
            "volume": excluded.volume,
            "quote_volume": excluded.quote_volume,
            "buy_volume": excluded.buy_volume,
            "sell_volume": excluded.sell_volume,
            "trade_count": excluded.trade_count,
            "is_finalized": excluded.is_finalized,
        },
        where=(
            Candle.is_finalized.is_(False)
            | excluded.is_finalized.is_(True)
        ),
    ).returning(Candle.id)

    result = await session.execute(statement)

    return len(result.scalars().all())


async def get_candle(
    session: AsyncSession,
    symbol: str,
    interval: str,
    open_time,
) -> Candle | None:
    """Retrieve a candle by its unique market timestamp."""

    statement = select(Candle).where(
        Candle.exchange == "binance",
        Candle.market_type == "spot",
        Candle.symbol == symbol.upper(),
        Candle.interval == interval,
        Candle.open_time == open_time,
    )

    return await session.scalar(statement)


async def get_recent_candles(
    session: AsyncSession,
    symbol: str,
    interval: str,
    limit: int = 100,
    finalized_only: bool = False,
) -> list[Candle]:
    """Retrieve recent candles for a market and timeframe."""

    if interval not in {"1m", "5m", "15m", "1h"}:
        raise ValueError("Unsupported candle interval.")

    if not 1 <= limit <= 5000:
        raise ValueError("Limit must be between 1 and 5000.")

    statement = select(Candle).where(
        Candle.symbol == symbol.upper(),
        Candle.interval == interval,
    )

    if finalized_only:
        statement = statement.where(Candle.is_finalized.is_(True))

    statement = (
        statement
        .order_by(Candle.open_time.desc())
        .limit(limit)
    )

    result = await session.scalars(statement)

    return list(result.all())
