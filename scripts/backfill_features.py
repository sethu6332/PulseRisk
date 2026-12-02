import argparse
import asyncio
from datetime import timedelta

from sqlalchemy import select

from pulserisk.features.market_features import compute_market_features
from pulserisk.market.candles import CandleSnapshot
from pulserisk.storage.database import SessionFactory, close_database
from pulserisk.storage.feature_repository import upsert_features
from pulserisk.storage.models import Candle


def to_snapshot(row: Candle) -> CandleSnapshot:
    return CandleSnapshot(
        exchange=row.exchange,
        market_type=row.market_type,
        symbol=row.symbol,
        interval=row.interval,
        open_time=row.open_time,
        close_time=row.close_time,
        open=row.open,
        high=row.high,
        low=row.low,
        close=row.close,
        volume=row.volume,
        quote_volume=row.quote_volume,
        buy_volume=row.buy_volume,
        sell_volume=row.sell_volume,
        trade_count=row.trade_count,
        is_finalized=row.is_finalized,
    )


def split_contiguous(candles):
    segments = []
    current = []

    for candle in candles:
        if current and candle.open_time - current[-1].open_time != timedelta(minutes=1):
            segments.append(current)
            current = []

        current.append(candle)

    if current:
        segments.append(current)

    return [segment for segment in segments if len(segment) >= 61]


async def main(symbol: str, batch_size: int) -> None:
    total_candles = 0
    total_features = 0

    try:
        async with SessionFactory() as session:
            statement = (
                select(Candle)
                .where(
                    Candle.exchange == "binance",
                    Candle.market_type == "spot",
                    Candle.symbol == symbol,
                    Candle.interval == "1m",
                    Candle.is_finalized.is_(True),
                )
                .order_by(Candle.open_time.asc())
            )
            rows = list((await session.scalars(statement)).all())

        snapshots = [to_snapshot(row) for row in rows]
        segments = split_contiguous(snapshots)
        total_candles = len(snapshots)

        batch = []

        for segment in segments:
            for end in range(60, len(segment)):
                window = segment[end - 60 : end + 1]
                batch.append(compute_market_features(window))

                if len(batch) >= batch_size:
                    async with SessionFactory() as session:
                        async with session.begin():
                            await upsert_features(session, batch)

                    total_features += len(batch)
                    print(f"Features persisted: {total_features}")
                    batch.clear()

        if batch:
            async with SessionFactory() as session:
                async with session.begin():
                    await upsert_features(session, batch)

            total_features += len(batch)

        print("\nFEATURE BACKFILL COMPLETE")
        print(f"Symbol:              {symbol}")
        print(f"Finalized candles:   {total_candles}")
        print(f"Contiguous segments: {len(segments)}")
        print(f"Features generated:  {total_features}")

    finally:
        await close_database()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args()

    if args.batch_size < 1:
        parser.error("--batch-size must be positive")

    asyncio.run(main(args.symbol.upper(), args.batch_size))
