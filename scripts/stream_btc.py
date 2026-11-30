import asyncio
import logging

from pydantic import ValidationError

from pulserisk.ingestion.binance import BinanceTradeStream
from pulserisk.schemas.market import BinanceSpotTrade


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)


async def main() -> None:
    stream = BinanceTradeStream("BTCUSDT")

    print("\nConnecting to Binance...")
    print(f"Stream: {stream.url}")
    print("-" * 90)

    valid_count = 0

    async for raw_message in stream.messages(limit=10):
        try:
            trade = BinanceSpotTrade.model_validate_json(raw_message)

        except ValidationError:
            logging.exception("Invalid Binance trade event")
            continue

        valid_count += 1

        print(
            f"{trade.trade_time.isoformat()} | "
            f"{trade.symbol} | "
            f"{trade.aggressor_side:4} | "
            f"Price: {trade.price} | "
            f"Quantity: {trade.quantity} | "
            f"Value: {trade.quote_quantity}"
        )

    print("-" * 90)
    print(f"Successfully processed {valid_count} valid trades.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nStream stopped by user.")
