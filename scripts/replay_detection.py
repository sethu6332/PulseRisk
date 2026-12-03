import argparse
import asyncio
import csv
import json
from pathlib import Path

from sqlalchemy import select

from pulserisk.detection.online_iforest import FEATURE_NAMES, OnlineMarketDetector
from pulserisk.market.candles import CandleSnapshot
from pulserisk.replay import (
    RawScoreReplay,
    ReplayDataset,
    build_replay_dataset,
    run_raw_score_replay,
)
from pulserisk.storage.database import SessionFactory, close_database
from pulserisk.storage.models import Candle


def to_snapshot(row: Candle) -> CandleSnapshot:
    """Convert a persisted candle row into the immutable market snapshot."""

    return CandleSnapshot(
        exchange=row.exchange,
        market_type=row.market_type,
        symbol=row.symbol,
        interval="1m",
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


async def load_candles(symbol: str) -> list[CandleSnapshot]:
    """Load finalized one-minute candles in timestamp order."""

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

    return [to_snapshot(row) for row in rows]


def write_scores_csv(path: Path, replay: RawScoreReplay) -> None:
    """Write replay results to a local CSV file, never to PostgreSQL."""

    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "segment_id",
        "feature_time",
        "raw_score",
        "samples_seen",
        *FEATURE_NAMES,
    ]

    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()

        for item in replay.scores:
            row = {
                "segment_id": item.segment_id,
                "feature_time": item.features.feature_time.isoformat(),
                "raw_score": item.raw_score,
                "samples_seen": item.samples_seen,
            }
            row.update(
                {
                    name: float(getattr(item.features, name))
                    for name in FEATURE_NAMES
                }
            )
            writer.writerow(row)


def build_report(
    dataset: ReplayDataset,
    replay: RawScoreReplay,
    output_path: Path | None,
) -> dict:
    raw_scores = [item.raw_score for item in replay.scores]
    scored_by_segment: dict[str, int] = {}

    for item in replay.scores:
        key = str(item.segment_id)
        scored_by_segment[key] = scored_by_segment.get(key, 0) + 1

    return {
        "symbol": dataset.symbol,
        "exchange": "binance",
        "market_type": "spot",
        "input": {
            "finalized_1m_candles": dataset.candle_count,
            "reconstructed_features": len(dataset.feature_points),
            "persisted_feature_table_used": False,
            "segments": [
                {
                    "segment_id": segment.segment_id,
                    "candles": segment.candle_count,
                    "first_candle_time": segment.first_candle_time.isoformat(),
                    "last_candle_time": segment.last_candle_time.isoformat(),
                    "reconstructed_features": segment.feature_count,
                }
                for segment in dataset.segments
            ],
            "gaps": [
                {
                    "previous_candle_time": gap.previous_candle_time.isoformat(),
                    "next_candle_time": gap.next_candle_time.isoformat(),
                    "missing_minutes": gap.missing_minutes,
                }
                for gap in dataset.gaps
            ],
        },
        "detector": {
            "name": "PySAD OnlineIsolationForest",
            "warmup_features": replay.warmup_samples,
            "scored_observations": len(replay.scores),
            "scored_by_segment": scored_by_segment,
            "raw_score_min": min(raw_scores) if raw_scores else None,
            "raw_score_max": max(raw_scores) if raw_scores else None,
            "raw_score_mean": (
                sum(raw_scores) / len(raw_scores) if raw_scores else None
            ),
        },
        "calibration": "not_run",
        "alert_generation": "disabled",
        "production_database_writes": False,
        "csv_output": str(output_path) if output_path else None,
    }


async def main(symbol: str, warmup_samples: int, output_path: Path | None) -> None:
    try:
        candles = await load_candles(symbol)

        if not candles:
            raise RuntimeError(f"No finalized 1m candles found for {symbol}.")

        dataset = build_replay_dataset(candles)
        detector = OnlineMarketDetector

        replay = run_raw_score_replay(
            dataset,
            warmup_samples=warmup_samples,
            detector_factory=detector,
        )

        if output_path is not None:
            write_scores_csv(output_path, replay)

        print(json.dumps(build_report(dataset, replay, output_path), indent=2))

    finally:
        await close_database()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=(
            "Replay BTCUSDT market features chronologically. "
            "This script does not write scores or alerts to PostgreSQL."
        )
    )
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--warmup-samples", type=int, default=2048)
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional CSV path for raw replay scores.",
    )
    args = parser.parse_args()

    if args.warmup_samples < 1:
        parser.error("--warmup-samples must be positive")

    asyncio.run(
        main(
            args.symbol.upper(),
            args.warmup_samples,
            args.output,
        )
    )
