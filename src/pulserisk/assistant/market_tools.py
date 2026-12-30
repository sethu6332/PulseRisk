"""Fixed, read-only, parameterized market intelligence tools."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.analytics.market_analytics import (
    get_market_analytics_peaks,
    get_market_analytics_summary,
    get_market_incident_outcome_analytics,
    validate_analytics_window,
)
from pulserisk.assistant.health import HEALTH_TOOLS, read_health
from pulserisk.assistant.operations import GUIDE
from pulserisk.assistant.schemas import AssistantIntent
from pulserisk.assistant.statistics import window_statistics
from pulserisk.detection.online_iforest import FEATURE_NAMES
from pulserisk.storage.models import (
    Candle,
    MarketAlertRecord,
    MarketFeatureRecord,
    MarketIncidentRecord,
    ModelScoreRecord,
)


def _number(value: Any) -> float | int | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    return value


def _features(snapshot):
    if not isinstance(snapshot, dict):
        return {}
    return {
        name: snapshot[name]
        for name in FEATURE_NAMES
        if isinstance(snapshot.get(name), (float, int))
    }


def _incident_dict(item: MarketIncidentRecord) -> dict[str, Any]:
    return {
        "id": item.id,
        "symbol": item.symbol,
        "start_time": item.start_time.isoformat(),
        "end_time": item.end_time.isoformat(),
        "alert_span_seconds": (item.end_time - item.start_time).total_seconds(),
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
        "peak_feature_snapshot": _features(item.peak_feature_snapshot),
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
        "features": _features((item.evidence or {}).get("features")),
        "model_score_id": item.model_score_id,
    }


async def get_incidents(
    session: AsyncSession,
    symbol: str,
    severity: str | None = None,
    since: datetime | None = None,
    limit: int = 20,
    *,
    filters: AssistantIntent | None = None,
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
    if filters:
        statement = filtered(
            statement, filters, MarketIncidentRecord, MarketIncidentRecord.start_time
        )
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
    symbol: str | None = None,
) -> dict[str, Any] | None:
    """Return one persisted incident and its linked alerts without changing state."""
    if incident_id <= 0:
        raise ValueError("incident_id must be positive.")
    incident = await session.scalar(
        select(MarketIncidentRecord).where(MarketIncidentRecord.id == incident_id)
    )
    if incident is None or (symbol and incident.symbol != symbol):
        return None
    alerts = list(
        (
            await session.scalars(
                select(MarketAlertRecord)
                .where(
                    MarketAlertRecord.incident_id == incident_id,
                    MarketAlertRecord.symbol == incident.symbol,
                )
                .limit(100)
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
        "summary": summary.model_dump(mode="json", exclude={"source_candle_ids"}),
        "statistics": await window_statistics(session, symbol, start_time, end_time),
        "peaks": peaks.model_dump(mode="json"),
        "incident_outcomes": outcomes.model_dump(mode="json"),
    }


async def get_alerts(
    session: AsyncSession,
    symbol: str,
    status: str | None = None,
    limit: int = 30,
    *,
    filters: AssistantIntent | None = None,
) -> dict[str, Any]:
    """Return read-only alerts for one symbol and optional lifecycle status."""
    normalized = symbol.strip().upper()
    if not normalized.isalnum():
        raise ValueError("Invalid market symbol.")
    if status is not None and status not in {"open", "acknowledged", "resolved"}:
        raise ValueError("Invalid alert status.")
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100.")
    statement = select(MarketAlertRecord).where(MarketAlertRecord.symbol == normalized)
    if filters:
        if filters.alert_ids:
            statement = statement.where(MarketAlertRecord.id.in_(filters.alert_ids))
            limit = len(filters.alert_ids)
        else:
            statement = filtered(
                statement, filters, MarketAlertRecord, MarketAlertRecord.feature_time
            )
    if status and not (filters and filters.alert_ids):
        statement = statement.where(MarketAlertRecord.status == status)
    rows = list(
        (
            await session.scalars(
                statement.order_by(
                    MarketAlertRecord.feature_time.desc(), MarketAlertRecord.id.desc()
                ).limit(limit)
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
    *,
    controller=None,
) -> dict[str, Any]:
    """Dispatch to an explicit allowlist; no dynamic SQL or arbitrary tool lookup."""
    tool = intent.market_tool
    if tool in HEALTH_TOOLS:
        result = await read_health(session, controller, intent)
    elif tool == "get_product_guide":
        result = {"lines": [GUIDE.get(intent.query, GUIDE["product"])]}
    elif tool == "get_incidents":
        result = await get_incidents(
            session,
            symbol=intent.symbol,
            severity=intent.severity,
            since=intent.since,
            limit=intent.limit,
            filters=intent,
        )
    elif tool == "get_incident_detail":
        if intent.incident_id is None:
            raise ValueError("incident_id is required for get_incident_detail.")
        result = await get_incident_detail(session, intent.incident_id, intent.symbol)
    elif tool == "compare_incidents":
        result = await compare_incidents(session, intent.symbol, intent.incident_ids)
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
            filters=intent,
        )
    elif tool in {"get_scores", "get_candles", "get_features"}:
        result = await series(session, intent)
    elif tool in ("get_direction", "get_direction_accuracy"):
        from pulserisk.trends.routes import direction

        result = await direction(intent.symbol, session, 1)
    elif tool in ("get_trend", "get_trend_history"):
        from pulserisk.trends.routes import current, episodes

        result = (
            await current(intent.symbol, session)
            if tool == "get_trend"
            else await episodes(intent.symbol, session, intent.limit)
        )
    elif tool == "get_overview":
        from pulserisk.api.main import market_overview

        result = jsonable_encoder(await market_overview(intent.symbol, session))
    else:
        raise ValueError("No approved market tool was selected.")

    if result and intent.previous:
        result = await predecessor(session, intent, result)
        tool = "compare_incidents" if "incidents" in result else "get_alerts"
    if result and tool == "get_alerts":
        if intent.alert_ids and result["alerts"]:
            await add_alert_context(session, intent.symbol, result["alerts"])
        result["missing_ids"] = [
            i for i in intent.alert_ids if i not in {r["id"] for r in result["alerts"]}
        ]
    if result and tool in ("get_alerts", "compare_incidents"):
        rows = result.get("alerts", result.get("incidents"))
        if len(rows) == 2:
            result["comparison"] = compare_pair(*rows)
    result = jsonable_encoder(result)
    return ToolResult(
        tool=tool, result=result, sources=_market_sources(tool, result)
    ).model_dump()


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
            for name in ("summary", "statistics", "peaks", "incident_outcomes")
        ]
    elif "rows" in result:
        records = [
            (f"market:{tool}:{r['id']}", tool.removeprefix("get_"), r)
            for r in result["rows"]
        ]
    records.insert(0, (f"market:query:{tool}", f"Market query result: {tool}", result))
    return [
        {
            "source_ref": ref,
            "source_type": "market_record",
            "label": label,
            "excerpt": str(record)[:2000],
        }
        for ref, label, record in records
    ]


class ToolResult(BaseModel):
    tool: str
    result: dict[str, Any] | None
    sources: list[dict[str, str]]


def filtered(statement, intent, model, timestamp):
    if intent.severities:
        statement = statement.where(model.severity.in_(intent.severities))
    if intent.start_time or intent.since:
        statement = statement.where(timestamp >= (intent.start_time or intent.since))
    if intent.end_time:
        statement = statement.where(timestamp < intent.end_time)
    return statement


async def predecessor(session, intent, result):
    incident = result.get("incident")
    if incident:
        model = MarketIncidentRecord
        timestamp = model.start_time
        before = incident["start_time"]
    elif result.get("alerts"):
        model = MarketAlertRecord
        timestamp = model.feature_time
        before = result["alerts"][0]["feature_time"]
    else:
        return result
    statement = select(model).where(
        model.symbol == intent.symbol, timestamp < datetime.fromisoformat(before)
    )
    if intent.severities:
        statement = statement.where(model.severity.in_(intent.severities))
    row = await session.scalar(
        statement.order_by(timestamp.desc(), model.id.desc()).limit(1)
    )
    if incident:
        result = {"incidents": [incident] + ([_incident_dict(row)] if row else [])}
    elif row:
        result["alerts"].append(_alert_dict(row))
        result["count"] = 2
    result["previous_found"] = row is not None
    return result


def compare_pair(first, second):
    def metrics(row):
        return {
            **row,
            **(row.get("features") or row.get("peak_feature_snapshot") or {}),
        }

    a, b = metrics(first), metrics(second)
    keys = (
        "calibrated_score",
        "peak_calibrated_score",
        "alert_span_seconds",
        "base_volume",
        "volatility_5m",
        "volatility_15m",
        "volatility_1h",
        "relative_volume_1m",
        "volume_imbalance_1m",
        "trade_count_ratio",
    )
    return {
        "first_id": first["id"],
        "second_id": second["id"],
        "same_severity": first["severity"] == second["severity"],
        "first_minus_second": {
            k: a[k] - b[k]
            for k in keys
            if all(isinstance(x.get(k), (int, float)) for x in (a, b))
        },
    }


async def add_alert_context(session, symbol, alerts):
    """Join each selected alert to its score and exact finalized feature candle."""
    times = [datetime.fromisoformat(a["feature_time"]) for a in alerts]
    scores = (
        await session.scalars(
            select(ModelScoreRecord)
            .where(
                ModelScoreRecord.symbol == symbol,
                ModelScoreRecord.id.in_([a["model_score_id"] for a in alerts]),
            )
            .limit(len(alerts))
        )
    ).all()
    candles = (
        await session.scalars(
            select(Candle)
            .where(
                Candle.exchange == "binance",
                Candle.market_type == "spot",
                Candle.symbol == symbol,
                Candle.interval == "1m",
                Candle.is_finalized.is_(True),
                Candle.open_time.in_([t - timedelta(minutes=1) for t in times]),
            )
            .limit(len(alerts))
        )
    ).all()
    by_time = {c.open_time + timedelta(minutes=1): c for c in candles}
    by_id = {s.id: s for s in scores}
    for alert, time in zip(alerts, times, strict=True):
        score = by_id.get(alert["model_score_id"])
        alert["raw_score"] = score.score if score else None
        if score and not alert["features"]:
            alert["features"] = _features(score.feature_snapshot)
        candle = by_time.get(time)
        alert["finalized_1m"] = (
            dict(
                id=candle.id,
                open_time=candle.open_time.isoformat(),
                close=float(candle.close),
                base_volume=float(candle.volume),
                buy_volume=float(candle.buy_volume),
                sell_volume=float(candle.sell_volume),
            )
            if candle
            else None
        )


async def series(session, intent):
    model, time = {
        "get_candles": (Candle, Candle.open_time),
        "get_features": (MarketFeatureRecord, MarketFeatureRecord.feature_time),
        "get_scores": (ModelScoreRecord, ModelScoreRecord.feature_time),
    }[intent.market_tool]
    stmt = select(model).where(
        model.symbol == intent.symbol,
        model.exchange == "binance",
        model.market_type == "spot",
    )
    if model is Candle:
        stmt = stmt.where(
            model.interval == intent.interval, model.is_finalized.is_(True)
        )
    if intent.start_time:
        stmt = stmt.where(time >= intent.start_time)
    if intent.end_time:
        stmt = stmt.where(time < intent.end_time)
    rows = (
        await session.scalars(
            stmt.order_by(time.desc(), model.id.desc()).limit(intent.limit)
        )
    ).all()
    return {
        "symbol": intent.symbol,
        "rows": [
            {
                c.name: getattr(r, c.name)
                for c in model.__table__.columns
                if c.name not in {"model_parameters", "feature_snapshot"}
            }
            for r in rows
        ],
    }
