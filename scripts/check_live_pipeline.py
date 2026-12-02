import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from pulserisk.storage.database import SessionFactory, close_database
from pulserisk.storage.models import Candle, RawTrade


async def main():
    cutoff = datetime.now(UTC) - timedelta(minutes=2)

    try:
        async with SessionFactory() as session:
            recent_trades = await session.scalar(
                select(func.count())
                .select_from(RawTrade)
                .where(
                    RawTrade.symbol == "BTCUSDT",
                    RawTrade.trade_time >= cutoff,
                )
            )

            latest_trade = await session.scalar(
                select(func.max(RawTrade.trade_time))
                .where(RawTrade.symbol == "BTCUSDT")
            )

            latest_candle = await session.scalar(
                select(func.max(Candle.open_time)).where(
                    Candle.symbol == "BTCUSDT",
                    Candle.interval == "1m",
                )
            )

            print("\nPULSERISK LIVE PIPELINE")
            print("-----------------------")
            print(f"Trades in last 2 minutes: {recent_trades}")
            print(f"Latest trade:             {latest_trade}")
            print(f"Latest 1m candle:         {latest_candle}")
    finally:
        await close_database()


if __name__ == "__main__":
    asyncio.run(main())
