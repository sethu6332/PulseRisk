import argparse
import asyncio
import logging

from pulserisk.ingestion.binance import BinanceTradeStream
from pulserisk.ingestion.service import BinanceTradeIngestor

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest live Binance Spot trades into PostgreSQL."
    )

    parser.add_argument(
        "--symbol",
        default="BTCUSDT",
        help="Trading symbol (default: BTCUSDT)",
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=100,
        help="Number of WebSocket messages to receive.",
    )

    parser.add_argument(
        "--continuous",
        action="store_true",
        help="Continue streaming until interrupted.",
    )

    parser.add_argument(
        "--batch-size",
        type=int,
        default=50,
        help="Number of trades per database transaction.",
    )

    args = parser.parse_args()

    if args.limit < 1:
        parser.error("--limit must be positive.")

    stream = BinanceTradeStream(args.symbol)

    ingestor = BinanceTradeIngestor(
        stream=stream,
        batch_size=args.batch_size,
    )

    print(f"Starting PulseRisk ingestion: {args.symbol}")
    print(f"Stream: {stream.url}")
    print(f"Batch size: {args.batch_size}")

    limit = None if args.continuous else args.limit

    summary = await ingestor.run(limit=limit)

    print("\nIngestion summary")
    print("-" * 40)
    print(f"Messages received: {summary.messages_received}")
    print(f"Valid trades:      {summary.valid_trades}")
    print(f"Invalid messages:  {summary.invalid_messages}")
    print(f"Inserted trades:   {summary.inserted_trades}")
    print(f"Duplicates:        {summary.duplicate_trades}")
    print(f"Recovered historical trades: {summary.recovered_trades}")
    print(f"Recovered and inserted:      {summary.recovered_inserted}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nIngestion interrupted by user.")
