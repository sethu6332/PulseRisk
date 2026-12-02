import argparse
import asyncio
import logging
from datetime import UTC, datetime, timedelta

from pulserisk.market.history import BinanceCandleHistory
from pulserisk.storage.candle_repository import upsert_candles
from pulserisk.storage.database import SessionFactory

logging.basicConfig(level=logging.INFO)


async def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--days", type=int, default=7)

    args = parser.parse_args()

    if not 1 <= args.days <= 365:
        parser.error("--days must be between 1 and 365")

    symbol = args.symbol.upper()

    end = datetime.now(UTC)
    start = end - timedelta(days=args.days)

    start_ms = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)

    client = BinanceCandleHistory()

    for interval in ("1m", "5m", "15m", "1h"):
        total = 0

        async for batch in client.iter_candles(
            symbol, interval, start_ms, end_ms
        ):
            async with SessionFactory() as session:
                async with session.begin():
                    total += await upsert_candles(session, batch)

        print(f"{symbol} {interval}: {total} candles processed")


if __name__ == "__main__":
    asyncio.run(main())
