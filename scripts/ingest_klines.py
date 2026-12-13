import argparse
import asyncio
import logging

from pulserisk.ingestion.kline_service import BinanceKlineIngestor
from pulserisk.ingestion.klines import BinanceKlineStream

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Backfill historical Binance 1m Klines, then ingest live updates."
        )
    )
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument(
        "--backfill-days",
        type=int,
        default=7,
        help=(
            "Rolling gap-recovery lookback (1-365 days); older ingestion "
            "outages are caught up from the latest stored candle."
        ),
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

    args = parser.parse_args()

    if not 1 <= args.backfill_days <= 365:
        parser.error("--backfill-days must be between 1 and 365.")
    if args.limit < 1:
        parser.error("--limit must be positive.")

    stream = BinanceKlineStream(args.symbol)
    ingestor = BinanceKlineIngestor(stream)

    print(f"Starting PulseRisk Kline ingestion: {stream.symbol}")
    print(f"REST endpoint: {ingestor.history_client.BASE_URL}")
    print(f"WebSocket: {stream.url}")
    print(f"REST gap-recovery window: {args.backfill_days} day(s)")

    summary = await ingestor.run(
        limit=None if args.continuous else args.limit,
        backfill_days=args.backfill_days,
    )

    print("\nKline ingestion summary")
    print("-" * 40)
    print(f"Historical candles: {summary.historical_candles}")
    print(f"WebSocket messages: {summary.stream_messages}")
    print(f"Persisted updates:  {summary.persisted_updates}")
    print(f"Finalized updates:  {summary.finalized_updates}")
    print(f"Invalid messages:   {summary.invalid_messages}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nKline ingestion interrupted by user.")
