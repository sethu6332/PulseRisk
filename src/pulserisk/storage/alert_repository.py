from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.storage.models import MarketAlertRecord

AlertSeverity = Literal["medium", "high", "critical"]
AlertStatus = Literal["open", "acknowledged", "resolved"]

UNIQUE_CONSTRAINT = "uq_market_alerts_model_score"


async def create_alert(
    session: AsyncSession,
    *,
    model_score_id: int,
    symbol: str,
    feature_time: datetime,
    calibrated_score: float,
    alert_threshold: float,
    severity: AlertSeverity,
    evidence: Mapping[str, Any],
) -> int | None:
    """Create an alert once for a model score.

    Return the new alert ID, or None if an alert already exists.
    The caller controls the transaction.
    """
    if severity not in {"medium", "high", "critical"}:
        raise ValueError("Invalid alert severity.")

    if not 0.0 <= calibrated_score <= 1.0:
        raise ValueError("Calibrated score must be between 0 and 1.")

    if not 0.0 <= alert_threshold <= 1.0:
        raise ValueError("Alert threshold must be between 0 and 1.")

    statement = (
        insert(MarketAlertRecord)
        .values(
            model_score_id=model_score_id,
            symbol=symbol.upper(),
            feature_time=feature_time,
            calibrated_score=calibrated_score,
            alert_threshold=alert_threshold,
            severity=severity,
            status="open",
            evidence=dict(evidence),
        )
        .on_conflict_do_nothing(constraint=UNIQUE_CONSTRAINT)
        .returning(MarketAlertRecord.id)
    )

    result = await session.execute(statement)
    return result.scalar_one_or_none()


async def get_alert(
    session: AsyncSession,
    alert_id: int,
) -> MarketAlertRecord | None:
    """Retrieve an alert by its database ID."""
    statement = select(MarketAlertRecord).where(MarketAlertRecord.id == alert_id)
    return await session.scalar(statement)


async def get_recent_alerts(
    session: AsyncSession,
    *,
    symbol: str | None = None,
    status: AlertStatus | None = None,
    limit: int = 100,
) -> list[MarketAlertRecord]:
    """Retrieve recent alerts, optionally filtered by symbol and status."""
    if not 1 <= limit <= 1000:
        raise ValueError("Limit must be between 1 and 1000.")

    statement = select(MarketAlertRecord)

    if symbol is not None:
        statement = statement.where(MarketAlertRecord.symbol == symbol.upper())

    if status is not None:
        if status not in {"open", "acknowledged", "resolved"}:
            raise ValueError("Invalid alert status.")

        statement = statement.where(MarketAlertRecord.status == status)

    statement = statement.order_by(MarketAlertRecord.created_at.desc()).limit(limit)

    result = await session.scalars(statement)
    return list(result.all())


async def acknowledge_alert(
    session: AsyncSession,
    alert_id: int,
) -> bool:
    """Acknowledge an open alert. Return False if it cannot be changed."""
    statement = (
        update(MarketAlertRecord)
        .where(
            MarketAlertRecord.id == alert_id,
            MarketAlertRecord.status == "open",
        )
        .values(
            status="acknowledged",
            acknowledged_at=datetime.now(UTC),
        )
        .returning(MarketAlertRecord.id)
    )

    result = await session.execute(statement)
    return result.scalar_one_or_none() is not None


async def resolve_alert(
    session: AsyncSession,
    alert_id: int,
) -> bool:
    """Resolve an open or acknowledged alert."""
    statement = (
        update(MarketAlertRecord)
        .where(
            MarketAlertRecord.id == alert_id,
            MarketAlertRecord.status.in_(["open", "acknowledged"]),
        )
        .values(
            status="resolved",
            resolved_at=datetime.now(UTC),
        )
        .returning(MarketAlertRecord.id)
    )

    result = await session.execute(statement)
    return result.scalar_one_or_none() is not None
