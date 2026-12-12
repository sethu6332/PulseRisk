"""Replay persisted historical features in chronological order per symbol."""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from sqlalchemy import select

from pulserisk.evaluation.calibration import evaluate_calibration_sensitivity
from pulserisk.evaluation.detection import run_chronological_replay
from pulserisk.evaluation.reporting import (
    build_report,
    metric,
    package_version,
    write_report_atomic,
)
from pulserisk.features.market_features import MarketFeatures
from pulserisk.storage.database import SessionFactory, close_database
from pulserisk.storage.models import MarketFeatureRecord

ROOT = Path(__file__).resolve().parents[1]


def parse_timestamp(value: str | None, name: str) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{name} must include a timezone offset.")
    return parsed


async def load_features(
    *,
    symbols: list[str],
    start_time: datetime | None,
    end_time: datetime | None,
) -> tuple[list[MarketFeatures], list[dict]]:
    statement = select(MarketFeatureRecord)
    if symbols:
        statement = statement.where(
            MarketFeatureRecord.symbol.in_([item.upper() for item in symbols])
        )
    if start_time is not None:
        statement = statement.where(MarketFeatureRecord.feature_time >= start_time)
    if end_time is not None:
        statement = statement.where(MarketFeatureRecord.feature_time < end_time)
    statement = statement.order_by(
        MarketFeatureRecord.feature_time.asc(),
        MarketFeatureRecord.symbol.asc(),
        MarketFeatureRecord.id.asc(),
    )
    async with SessionFactory() as session:
        rows = list((await session.scalars(statement)).all())

    features = [
        MarketFeatures(
            symbol=row.symbol,
            feature_time=row.feature_time,
            feature_version=row.feature_version,
            log_return_1m=float(row.log_return_1m),
            volatility_5m=float(row.volatility_5m),
            volatility_15m=float(row.volatility_15m),
            volatility_1h=float(row.volatility_1h),
            return_1h=float(row.return_1h),
            relative_volume_1m=float(row.relative_volume_1m),
            volume_imbalance_1m=float(row.volume_imbalance_1m),
            trade_count_ratio=float(row.trade_count_ratio),
        )
        for row in rows
    ]
    canonical = [
        {
            "symbol": row.symbol,
            "feature_time": row.feature_time.isoformat(),
            "feature_version": row.feature_version,
            **{
                name: float(getattr(row, name))
                for name in (
                    "log_return_1m",
                    "volatility_5m",
                    "volatility_15m",
                    "volatility_1h",
                    "return_1h",
                    "relative_volume_1m",
                    "volume_imbalance_1m",
                    "trade_count_ratio",
                )
            },
        }
        for row in rows
    ]
    return features, canonical


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", action="append", default=[])
    parser.add_argument("--start-time")
    parser.add_argument("--end-time")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    start_time = parse_timestamp(args.start_time, "start_time")
    end_time = parse_timestamp(args.end_time, "end_time")
    if start_time and end_time and start_time >= end_time:
        raise ValueError("start_time must be earlier than end_time.")

    try:
        features, canonical_rows = await load_features(
            symbols=args.symbol,
            start_time=start_time,
            end_time=end_time,
        )
        result = run_chronological_replay(features)
    finally:
        await close_database()

    scored_points = [
        point
        for point in result["points"]
        if point["raw_score"] is not None
    ]
    calibration_sensitivity = evaluate_calibration_sensitivity(
        [point["raw_score"] for point in scored_points],
        production_threshold=0.99,
        contexts=[
            {"symbol": point["symbol"], "regime": point["regime"]}
            for point in scored_points
        ],
    )
    serialized = json.dumps(canonical_rows, sort_keys=True, separators=(",", ":"))
    data_hash = sha256(serialized.encode("utf-8")).hexdigest()
    feature_versions = sorted({row["feature_version"] for row in canonical_rows})
    scored_count = result["sample_counts"]["scored_observations"]
    score_distribution_status = "passed" if scored_count else "not_evaluable"
    score_distribution_reason = (
        None if scored_count else "No historical feature rows were scored."
    )
    regime_metric_value = result["regime_summary"] if scored_count else None
    daily_frequency = (
        result["detection_frequency_per_day"] if scored_count else None
    )
    metrics = {
        "raw_score_count": metric(
            result["sample_counts"]["scored_observations"],
            definition=(
                "Number of historical feature observations scored during "
                "a fresh chronological replay."
            ),
            sample_count=result["sample_counts"]["observations"],
        ),
        "raw_score_distribution": metric(
            result["raw_score_distribution"],
            definition=(
                "Descriptive raw anomaly-score distribution; "
                "not an accuracy metric."
            ),
            status=score_distribution_status,
            reason=score_distribution_reason,
            sample_count=scored_count,
        ),
        "calibrated_score_distribution": metric(
            result["calibrated_score_distribution"],
            definition=(
                "Descriptive conformal calibrated-score distribution; "
                "not an event probability."
            ),
            status=score_distribution_status,
            reason=score_distribution_reason,
            sample_count=scored_count,
        ),
        "detection_frequency_by_regime": metric(
            regime_metric_value,
            definition=(
                "Per-regime alert rate per scored historical observation "
                "using fixed volatility boundaries."
            ),
            sample_count=scored_count,
            status="passed" if scored_count else "not_evaluable",
            reason=score_distribution_reason,
        ),
        "detection_frequency_per_day": metric(
            daily_frequency,
            definition=(
                "Replay alerts divided by distinct UTC calendar dates "
                "containing scored observations."
            ),
            status="passed" if scored_count else "not_evaluable",
            reason=score_distribution_reason,
            sample_count=scored_count,
        ),
        "market_event_precision": metric(
            None,
            definition=(
                "Alerts matching a verified market event within "
                "a documented horizon."
            ),
            status="not_evaluable",
            reason=(
                "No independently verified event labels and matching "
                "horizon were supplied."
            ),
        ),
        "market_event_recall": metric(
            None,
            definition="Verified market events detected by the replay.",
            status="not_evaluable",
            reason=(
                "No independently verified event labels and matching "
                "horizon were supplied."
            ),
        ),
        "false_positive_rate": metric(
            None,
            definition=(
                "False positive alerts divided by verified "
                "non-event opportunities."
            ),
            status="not_evaluable",
            reason="No manually verified event/non-event labels were supplied.",
        ),
    }
    report = build_report(
        evaluation_name="historical-market-detection-replay",
        datasets=[{
            "dataset_id": "pulserisk.postgres.market_features",
            "version": "snapshot-v1",
            "path": "postgresql:market_features",
            "sha256": data_hash,
            "data_origin": "historical_database_observations",
            "record_count": len(canonical_rows),
            "symbols": sorted({row["symbol"] for row in canonical_rows}),
            "feature_versions": feature_versions,
        }],
        configuration={
            "symbols": [item.upper() for item in args.symbol],
            "start_time": start_time.isoformat() if start_time else None,
            "end_time": end_time.isoformat() if end_time else None,
            "chronological_order": ["feature_time", "symbol", "id"],
            "gap_policy": (
                "reset per-symbol detector and calibrator; "
                "do not interpolate"
            ),
            "random_state": 42,
        },
        sample_counts=result["sample_counts"],
        metrics=metrics,
        model_metadata={
            "detector": "pysad.models.OnlineIsolationForest",
            "detector_package": "pysad",
            "detector_version": package_version("pysad"),
            "detector_config": {
                "num_trees": 100,
                "max_leaf_samples": 32,
                "window_size": 2048,
                "warmup_samples": 60,
                "random_state": 42,
            },
            "calibrator": (
                "pysad.transform.probability_calibration."
                "ConformalProbabilityCalibrator"
            ),
            "calibrator_package": "pysad",
            "calibrator_version": package_version("pysad"),
            "calibrator_config": {
                "window_size": 1000,
                "minimum_calibration_samples": 200,
                "alert_threshold": 0.99,
            },
        },
        feature_version=",".join(feature_versions) if feature_versions else None,
        missing_data=result["gaps"],
        limitations=result["limitations"] + [
            (
                "The replay is a fresh prequential pass over persisted "
                "feature records; it does not reproduce a historical "
                "deployed model checkpoint."
            ),
            (
                "The detector library and configuration must match "
                "the versions used in the target production run "
                "for strict reproducibility."
            ),
        ],
    )
    report["diagnostics"] = {
        **result,
        "calibration_sensitivity": calibration_sensitivity,
    }
    output = args.output or (
        ROOT / "evals" / "reports" /
        f"historical-detection-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    )
    if not output.is_absolute():
        output = ROOT / output
    destination = write_report_atomic(report, output)
    print(destination.as_posix())


if __name__ == "__main__":
    asyncio.run(main())
