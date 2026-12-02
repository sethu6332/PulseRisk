from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.storage.models import ModelScoreRecord


async def insert_model_score(
    session: AsyncSession,
    *,
    exchange: str,
    market_type: str,
    symbol: str,
    feature_time: datetime,
    model_name: str,
    model_version: str,
    feature_version: str,
    score: float,
    samples_seen: int,
    feature_snapshot: Mapping[str, Any],
    model_parameters: Mapping[str, Any],
) -> bool:
    """Insert a score once. Return False if it already exists."""
    statement = (
        insert(ModelScoreRecord)
        .values(
            exchange=exchange,
            market_type=market_type,
            symbol=symbol,
            feature_time=feature_time,
            model_name=model_name,
            model_version=model_version,
            feature_version=feature_version,
            score=score,
            samples_seen=samples_seen,
            feature_snapshot=dict(feature_snapshot),
            model_parameters=dict(model_parameters),
        )
        .on_conflict_do_nothing(constraint="uq_model_scores_identity")
        .returning(ModelScoreRecord.id)
    )

    result = await session.execute(statement)
    return result.scalar_one_or_none() is not None


async def get_model_score(
    session: AsyncSession,
    *,
    exchange: str,
    market_type: str,
    symbol: str,
    feature_time: datetime,
    model_name: str,
    model_version: str,
) -> ModelScoreRecord | None:
    statement = select(ModelScoreRecord).where(
        ModelScoreRecord.exchange == exchange,
        ModelScoreRecord.market_type == market_type,
        ModelScoreRecord.symbol == symbol,
        ModelScoreRecord.feature_time == feature_time,
        ModelScoreRecord.model_name == model_name,
        ModelScoreRecord.model_version == model_version,
    )

    result = await session.execute(statement)
    return result.scalar_one_or_none()


async def get_recent_model_scores(
    session: AsyncSession,
    *,
    symbol: str,
    limit: int = 100,
) -> list[ModelScoreRecord]:
    if limit < 1:
        raise ValueError("limit must be greater than zero")

    statement = (
        select(ModelScoreRecord)
        .where(ModelScoreRecord.symbol == symbol)
        .order_by(ModelScoreRecord.feature_time.desc())
        .limit(limit)
    )

    result = await session.execute(statement)
    return list(result.scalars().all())
