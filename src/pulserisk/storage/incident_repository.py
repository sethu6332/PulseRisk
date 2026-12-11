"""Persistence helpers for market incident episodes and their linked alerts."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.storage.models import MarketAlertRecord, MarketIncidentRecord


async def create_market_incident(
    session: AsyncSession,
    **values,
) -> MarketIncidentRecord:
    """Create an incident row. The caller owns the transaction."""
    incident = MarketIncidentRecord(**values)
    session.add(incident)
    await session.flush()
    return incident


async def get_market_incident(
    session: AsyncSession,
    *,
    symbol: str,
    incident_id: int,
) -> MarketIncidentRecord | None:
    statement = select(MarketIncidentRecord).where(
        MarketIncidentRecord.id == incident_id,
        MarketIncidentRecord.symbol == symbol.upper(),
    )
    return await session.scalar(statement)


async def list_market_incidents(
    session: AsyncSession,
    *,
    symbol: str,
    limit: int | None = None,
) -> list[MarketIncidentRecord]:
    """List persisted episodes in chronological order."""
    statement = (
        select(MarketIncidentRecord)
        .where(MarketIncidentRecord.symbol == symbol.upper())
        .order_by(
            MarketIncidentRecord.start_time.asc(),
            MarketIncidentRecord.id.asc(),
        )
    )
    if limit is not None:
        if limit < 1:
            raise ValueError("Limit must be greater than zero.")
        statement = statement.limit(limit)
    result = await session.scalars(statement)
    return list(result.all())


async def list_incident_alerts(
    session: AsyncSession,
    *,
    incident_ids: list[int] | tuple[int, ...],
) -> list[MarketAlertRecord]:
    """Return all alerts linked to the requested incidents."""
    if not incident_ids:
        return []
    statement = (
        select(MarketAlertRecord)
        .where(MarketAlertRecord.incident_id.in_(incident_ids))
        .order_by(MarketAlertRecord.feature_time.asc(), MarketAlertRecord.id.asc())
    )
    result = await session.scalars(statement)
    return list(result.all())
