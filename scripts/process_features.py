import argparse
import asyncio

from pulserisk.features.processor import MarketFeatureProcessor


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="BTCUSDT")
    args = parser.parse_args()

    processor = MarketFeatureProcessor()

    features = await processor.process_latest(args.symbol)

    if features is None:
        print("Insufficient finalized candle history. Need 61 candles.")
        return

    print("Market features calculated and persisted:")
    for name, value in vars(features).items():
        print(f"{name}: {value}")


if __name__ == "__main__":
    asyncio.run(main())
