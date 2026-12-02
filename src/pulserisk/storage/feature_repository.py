from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.features.market_features import MarketFeatures
from pulserisk.storage.models import MarketFeatureRecord

UNIQUE_CONSTRAINT = "uq_market_features_identity"


def _feature_values(features: MarketFeatures) -> dict:
    """Convert market features into database values."""

    return {
        "exchange": "binance",
        "market_type": "spot",
        "symbol": features.symbol,
        "feature_time": features.feature_time,
        "feature_version": features.feature_version,
        "log_return_1m": features.log_return_1m,
        "volatility_5m": features.volatility_5m,
        "volatility_15m": features.volatility_15m,
        "volatility_1h": features.volatility_1h,
        "return_1h": features.return_1h,
        "relative_volume_1m": features.relative_volume_1m,
        "volume_imbalance_1m": features.volume_imbalance_1m,
        "trade_count_ratio": features.trade_count_ratio,
    }


async def upsert_feature(
    session: AsyncSession,
    features: MarketFeatures,
) -> bool:
    """Insert or update one feature record."""

    return await upsert_features(session, [features]) == 1


async def upsert_features(
    session: AsyncSession,
    features: Sequence[MarketFeatures],
) -> int:
    """Insert or update multiple feature records."""

    if not features:
        return 0

    records = [_feature_values(item) for item in features]

    keys = [
        (
            row["exchange"],
            row["market_type"],
            row["symbol"],
            row["feature_time"],
            row["feature_version"],
        )
        for row in records
    ]

    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate feature keys in batch.")

    statement = insert(MarketFeatureRecord).values(records)

    update_values = {
        key: getattr(statement.excluded, key)
        for key in records[0]
        if key not in {
            "exchange",
            "market_type",
            "symbol",
            "feature_time",
            "feature_version",
        }
    }

    statement = statement.on_conflict_do_update(
        constraint=UNIQUE_CONSTRAINT,
        set_=update_values,
    ).returning(MarketFeatureRecord.id)

    result = await session.execute(statement)

    return len(result.scalars().all())


async def get_feature(
    session: AsyncSession,
    symbol: str,
    feature_time: datetime,
    feature_version: str = "v1",
) -> MarketFeatureRecord | None:
    """Retrieve a feature record by its unique identity."""

    statement = select(MarketFeatureRecord).where(
        MarketFeatureRecord.exchange == "binance",
        MarketFeatureRecord.market_type == "spot",
        MarketFeatureRecord.symbol == symbol.upper(),
        MarketFeatureRecord.feature_time == feature_time,
        MarketFeatureRecord.feature_version == feature_version,
    )

    return await session.scalar(statement)


async def get_recent_features(
    session: AsyncSession,
    symbol: str,
    limit: int = 100,
) -> list[MarketFeatureRecord]:
    """Retrieve recent feature records for an asset."""

    if not 1 <= limit <= 5000:
        raise ValueError("Limit must be between 1 and 5000.")

    statement = (
        select(MarketFeatureRecord)
        .where(
            MarketFeatureRecord.exchange == "binance",
            MarketFeatureRecord.market_type == "spot",
            MarketFeatureRecord.symbol == symbol.upper(),
        )
        .order_by(MarketFeatureRecord.feature_time.desc())
        .limit(limit)
    )

    result = await session.scalars(statement)

    return list(result.all())
