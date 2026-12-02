import argparse
import asyncio
from math import isfinite

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from pulserisk.detection.online_iforest import (
    FEATURE_NAMES,
    OnlineMarketDetector,
)
from pulserisk.features.market_features import MarketFeatures
from pulserisk.storage.database import SessionFactory, close_database
from pulserisk.storage.models import MarketFeatureRecord, ModelScoreRecord

MODEL_NAME = "online_iforest"
MODEL_VERSION = "1.0"

MODEL_PARAMETERS = {
    "library": "PySAD",
    "detector": "OnlineIsolationForest",
    "num_trees": 100,
    "max_leaf_samples": 32,
    "window_size": 2048,
    "warmup_samples": 60,
    "random_state": 42,
}


def convert_feature(row):
    return MarketFeatures(
        symbol=row.symbol,
        feature_time=row.feature_time,
        log_return_1m=float(row.log_return_1m),
        volatility_5m=float(row.volatility_5m),
        volatility_15m=float(row.volatility_15m),
        volatility_1h=float(row.volatility_1h),
        return_1h=float(row.return_1h),
        relative_volume_1m=float(row.relative_volume_1m),
        volume_imbalance_1m=float(row.volume_imbalance_1m),
        trade_count_ratio=float(row.trade_count_ratio),
        feature_version=row.feature_version,
    )


async def save_batch(records):
    if not records:
        return 0

    statement = (
        insert(ModelScoreRecord)
        .values(records)
        .on_conflict_do_nothing(constraint="uq_model_scores_identity")
    )

    async with SessionFactory() as session:
        async with session.begin():
            result = await session.execute(statement)
            return max(result.rowcount or 0, 0)


async def main(symbol: str, batch_size: int):
    inserted = 0
    generated = 0

    try:
        async with SessionFactory() as session:
            statement = (
                select(MarketFeatureRecord)
                .where(
                    MarketFeatureRecord.exchange == "binance",
                    MarketFeatureRecord.market_type == "spot",
                    MarketFeatureRecord.symbol == symbol,
                    MarketFeatureRecord.feature_version == "v1",
                )
                .order_by(MarketFeatureRecord.feature_time.asc())
            )
            rows = list((await session.scalars(statement)).all())

        history = [convert_feature(row) for row in rows]

        detector = OnlineMarketDetector()
        bootstrap_size = detector.window_size

        if len(history) <= bootstrap_size:
            raise RuntimeError(f"Need more than {bootstrap_size} historical features.")

        detector.bootstrap(history[:bootstrap_size])

        print(f"Bootstrapped observations: {detector.samples_seen}")

        batch = []

        for features in history[bootstrap_size:]:
            result = detector.process(features)

            if result.score is None:
                continue

            score = float(result.score)

            if not isfinite(score) or not 0 <= score <= 1:
                raise ValueError(f"Invalid raw score: {score}")

            batch.append(
                {
                    "exchange": "binance",
                    "market_type": "spot",
                    "symbol": symbol,
                    "feature_time": features.feature_time,
                    "model_name": MODEL_NAME,
                    "model_version": MODEL_VERSION,
                    "feature_version": features.feature_version,
                    "score": score,
                    "samples_seen": result.samples_seen,
                    "feature_snapshot": {
                        name: float(getattr(features, name)) for name in FEATURE_NAMES
                    },
                    "model_parameters": MODEL_PARAMETERS,
                }
            )

            generated += 1

            if len(batch) >= batch_size:
                inserted += await save_batch(batch)
                batch.clear()
                print(f"Scores generated: {generated}")

        if batch:
            inserted += await save_batch(batch)

        print("\nHISTORICAL SCORE BACKFILL COMPLETE")
        print(f"Symbol:           {symbol}")
        print(f"Features loaded:  {len(history)}")
        print(f"Scores generated: {generated}")
        print(f"Scores inserted:  {inserted}")
        print(f"Existing skipped: {generated - inserted}")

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
