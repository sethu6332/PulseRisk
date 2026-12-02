import asyncio
import sys

from sqlalchemy import func, select

from pulserisk.storage.database import SessionFactory, close_database
from pulserisk.storage.models import Candle, MarketFeatureRecord, ModelScoreRecord


async def main(symbol: str) -> None:
    try:
        async with SessionFactory() as session:
            conditions = (
                Candle.exchange == "binance",
                Candle.market_type == "spot",
                Candle.symbol == symbol,
                Candle.interval == "1m",
                Candle.is_finalized.is_(True),
            )

            candle_count = await session.scalar(
                select(func.count()).select_from(Candle).where(*conditions)
            )

            latest_candle = await session.scalar(
                select(func.max(Candle.open_time)).where(*conditions)
            )

            feature_count = await session.scalar(
                select(func.count())
                .select_from(MarketFeatureRecord)
                .where(MarketFeatureRecord.symbol == symbol)
            )

            score_count = await session.scalar(
                select(func.count())
                .select_from(ModelScoreRecord)
                .where(ModelScoreRecord.symbol == symbol)
            )

            print(f"\nDetection readiness: {symbol}")
            print(f"Finalized 1m candles: {candle_count}")
            print(f"Latest candle:        {latest_candle}")
            print(f"Feature records:      {feature_count}")
            print(f"Anomaly scores:       {score_count}")
            print(
                "Feature readiness:   "
                f"{'READY' if (candle_count or 0) >= 61 else 'NOT READY'}"
            )
    finally:
        await close_database()


if __name__ == "__main__":
    selected_symbol = sys.argv[1].upper() if len(sys.argv) > 1 else "BTCUSDT"
    asyncio.run(main(selected_symbol))
