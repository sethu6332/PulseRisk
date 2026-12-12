"""Fixed, read-only, parameterized market intelligence tools."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.analytics.market_analytics import (
    get_market_analytics_peaks,
    get_market_analytics_summary,
    get_market_incident_outcome_analytics,
    validate_analytics_window,
)
from pulserisk.assistant.schemas import AssistantIntent
from pulserisk.storage.models import MarketAlertRecord, MarketIncidentRecord


def _number(value: Any) -> float | int | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    return value


def _incident_dict(item: MarketIncidentRecord) -> dict[str, Any]:
    return {
        "id": item.id,
        "symbol": item.symbol,
        "start_time": item.start_time.isoformat(),
        "end_time": item.end_time.isoformat(),
        "severity": item.severity,
        "peak_calibrated_score": item.peak_calibrated_score,
        "peak_alert_id": item.peak_alert_id,
        "alert_count": item.alert_count,
        "open": _number(item.open),
        "high": _number(item.high),
        "low": _number(item.low),
        "close": _number(item.close),
        "price_range": _number(item.price_range),
        "base_volume": _number(item.base_volume),
        "quote_volume": _number(item.quote_volume),
        "buy_volume": _number(item.buy_volume),
        "sell_volume": _number(item.sell_volume),
        "trade_count": item.trade_count,
        "candle_count": item.candle_count,
        "peak_feature_snapshot": item.peak_feature_snapshot or {},
        "detector_metadata": item.detector_metadata or {},
    }


def _alert_dict(item: MarketAlertRecord) -> dict[str, Any]:
    return {
        "id": item.id,
        "incident_id": item.incident_id,
        "symbol": item.symbol,
        "feature_time": item.feature_time.isoformat(),
        "created_at": item.created_at.isoformat(),
        "calibrated_score": item.calibrated_score,
        "alert_threshold": item.alert_threshold,
        "severity": item.severity,
        "status": item.status,
        "evidence": item.evidence or {},
    }


async def get_incidents(
    session: AsyncSession,
    symbol: str,
    severity: str | None = None,
    since: datetime | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Return persisted incidents filtered by symbol, severity and start time."""
    symbol = symbol.strip().upper()
    if not symbol.isalnum():
        raise ValueError("Invalid market symbol.")
    if severity is not None and severity not in {"medium", "high", "critical"}:
        raise ValueError("Invalid incident severity.")
    if since is not None and (since.tzinfo is None or since.utcoffset() is None):
        raise ValueError("since must be timezone-aware.")
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100.")
    statement = select(MarketIncidentRecord).where(
        MarketIncidentRecord.symbol == symbol
    )
    if severity:
        statement = statement.where(MarketIncidentRecord.severity == severity)
    if since:
        statement = statement.where(MarketIncidentRecord.start_time >= since)
    statement = statement.order_by(
        MarketIncidentRecord.start_time.desc(),
        MarketIncidentRecord.id.desc(),
    ).limit(limit)
    rows = list((await session.scalars(statement)).all())
    return {
        "symbol": symbol,
        "count": len(rows),
        "incidents": [_incident_dict(row) for row in rows],
    }


async def get_incident_detail(
    session: AsyncSession,
    incident_id: int,
) -> dict[str, Any] | None:
    """Return one persisted incident and its linked alerts without changing state."""
    if incident_id <= 0:
        raise ValueError("incident_id must be positive.")
    incident = await session.scalar(
        select(MarketIncidentRecord).where(MarketIncidentRecord.id == incident_id)
    )
    if incident is None:
        return None
    alerts = list(
        (
            await session.scalars(
                select(MarketAlertRecord)
                .where(MarketAlertRecord.incident_id == incident_id)
                .order_by(
                    MarketAlertRecord.feature_time.asc(),
                    MarketAlertRecord.id.asc(),
                )
            )
        ).all()
    )
    return {
        "incident": _incident_dict(incident),
        "alerts": [_alert_dict(item) for item in alerts],
    }


async def compare_incidents(
    session: AsyncSession,
    symbol: str,
    incident_ids: list[int],
) -> dict[str, Any]:
    """Compare only the requested persisted incident IDs for the given symbol."""
    normalized = symbol.strip().upper()
    if not normalized.isalnum():
        raise ValueError("Invalid market symbol.")
    if not 2 <= len(incident_ids) <= 10:
        raise ValueError("Provide between two and ten incident IDs.")
    if len(incident_ids) != len(set(incident_ids)) or any(
        item <= 0 for item in incident_ids
    ):
        raise ValueError("incident_ids must be unique positive integers.")
    rows = list(
        (
            await session.scalars(
                select(MarketIncidentRecord)
                .where(
                    MarketIncidentRecord.symbol == normalized,
                    MarketIncidentRecord.id.in_(incident_ids),
                )
                .order_by(MarketIncidentRecord.start_time.asc())
            )
        ).all()
    )
    found = {row.id for row in rows}
    return {
        "symbol": normalized,
        "incidents": [_incident_dict(row) for row in rows],
        "not_found_or_wrong_symbol": [
            item for item in incident_ids if item not in found
        ],
    }


async def get_market_analytics(
    session: AsyncSession,
    symbol: str,
    start_time: datetime,
    end_time: datetime,
) -> dict[str, Any]:
    """Return exact aggregates from the existing PostgreSQL analytics service."""
    validate_analytics_window(start_time, end_time)
    normalized = symbol.strip().upper()
    if not normalized.isalnum():
        raise ValueError("Invalid market symbol.")
    summary = await get_market_analytics_summary(
        session, normalized, start_time, end_time
    )
    peaks = await get_market_analytics_peaks(
        session, normalized, start_time, end_time, limit=10
    )
    outcomes = await get_market_incident_outcome_analytics(
        session, normalized, start_time, end_time, limit=100, as_of=datetime.now(UTC)
    )
    return {
        "symbol": normalized,
        "start_time": start_time.isoformat(),
        "end_time": end_time.isoformat(),
        "summary": summary.model_dump(mode="json"),
        "peaks": peaks.model_dump(mode="json"),
        "incident_outcomes": outcomes.model_dump(mode="json"),
    }


async def get_alerts(
    session: AsyncSession,
    symbol: str,
    status: str | None = None,
    limit: int = 30,
) -> dict[str, Any]:
    """Return read-only alerts for one symbol and optional lifecycle status."""
    normalized = symbol.strip().upper()
    if not normalized.isalnum():
        raise ValueError("Invalid market symbol.")
    if status is not None and status not in {"open", "acknowledged", "resolved"}:
        raise ValueError("Invalid alert status.")
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100.")
    statement = select(MarketAlertRecord).where(
        MarketAlertRecord.symbol == normalized
    )
    if status:
        statement = statement.where(MarketAlertRecord.status == status)
    rows = list(
        (
            await session.scalars(
                statement.order_by(MarketAlertRecord.created_at.desc()).limit(limit)
            )
        ).all()
    )
    return {
        "symbol": normalized,
        "count": len(rows),
        "alerts": [_alert_dict(row) for row in rows],
    }


async def execute_market_tool(
    session: AsyncSession,
    intent: AssistantIntent,
) -> dict[str, Any]:
    """Dispatch to an explicit allowlist; no dynamic SQL or arbitrary tool lookup."""
    tool = intent.market_tool
    if tool == "get_incidents":
        result = await get_incidents(
            session,
            symbol=intent.symbol,
            severity=intent.severity,
            since=intent.since,
            limit=intent.limit,
        )
    elif tool == "get_incident_detail":
        if intent.incident_id is None:
            raise ValueError("incident_id is required for get_incident_detail.")
        result = await get_incident_detail(session, intent.incident_id)
    elif tool == "compare_incidents":
        result = await compare_incidents(
            session, intent.symbol, intent.incident_ids
        )
    elif tool == "get_market_analytics":
        end_time = intent.end_time or datetime.now(UTC)
        start_time = intent.start_time or end_time - timedelta(hours=24)
        result = await get_market_analytics(
            session, intent.symbol, start_time, end_time
        )
    elif tool == "get_alerts":
        result = await get_alerts(
            session,
            symbol=intent.symbol,
            status=intent.status,
            limit=intent.limit,
        )
    else:
        raise ValueError("No approved market tool was selected.")

    return {"tool": tool, "result": result, "sources": _market_sources(tool, result)}


def _market_sources(tool: str, result: Any) -> list[dict[str, Any]]:
    """Create stable evidence references from returned database records."""
    if result is None:
        return []
    records: list[tuple[str, str, Any]] = []
    if tool == "get_incidents":
        records = [
            (f"market:incident:{row['id']}", f"Incident #{row['id']}", row)
            for row in result["incidents"]
        ]
    elif tool == "get_incident_detail":
        incident = result.get("incident")
        if incident:
            records.append(
                (
                    f"market:incident:{incident['id']}",
                    f"Incident #{incident['id']}",
                    incident,
                )
            )
        records.extend(
            (f"market:alert:{row['id']}", f"Alert #{row['id']}", row)
            for row in result.get("alerts", [])
        )
    elif tool == "compare_incidents":
        records = [
            (f"market:incident:{row['id']}", f"Incident #{row['id']}", row)
            for row in result["incidents"]
        ]
    elif tool == "get_alerts":
        records = [
            (f"market:alert:{row['id']}", f"Alert #{row['id']}", row)
            for row in result["alerts"]
        ]
    elif tool == "get_market_analytics":
        records = [
            (f"market:analytics:{name}", f"PostgreSQL analytics: {name}", result[name])
            for name in ("summary", "peaks", "incident_outcomes")
        ]
    if records:
        records.insert(
            0,
            (f"market:query:{tool}", f"Market query result: {tool}", result),
        )
    else:
        records = [(f"market:query:{tool}", f"Market query result: {tool}", result)]
    return [
        {
            "source_ref": ref,
            "source_type": "market_record",
            "label": label,
            "excerpt": str(record)[:2000],
            "record": record,
        }
        for ref, label, record in records
    ]
