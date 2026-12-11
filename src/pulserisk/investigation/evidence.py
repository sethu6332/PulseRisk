"""Read-only PostgreSQL evidence assembly for incident investigation."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.analytics.market_analytics import (
    get_market_analytics_peaks,
    get_market_analytics_summary,
    get_market_incident_outcome_analytics,
)
from pulserisk.investigation.schemas import ObservedFact, SourceReference
from pulserisk.storage.models import (
    Candle,
    MarketAlertRecord,
    MarketFeatureRecord,
    MarketIncidentRecord,
    ModelScoreRecord,
)


class IncidentNotFoundError(LookupError):
    """Raised when the selected incident does not belong to the requested market."""


@dataclass
class CurrentIncidentEvidence:
    """Current incident records, immutable source registry and observed facts."""

    incident_start_time: datetime
    package: dict[str, Any]
    source_references: list[SourceReference]
    observed_facts: list[ObservedFact]
    missing_evidence: list[str]


def _number(value: Any) -> str:
    if value is None:
        return "not recorded"
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, float):
        return format(value, ".10g")
    return str(value)


def _timestamp(value: datetime | None) -> str:
    return value.isoformat() if value is not None else "not recorded"


def _add_source(
    registry: list[SourceReference],
    *,
    source_ref: str,
    source_type: str,
    record_id: int | None,
    symbol: str,
    timestamp: datetime | None,
    label: str,
    excerpt: str,
) -> None:
    registry.append(
        SourceReference(
            source_ref=source_ref,
            source_type=source_type,
            record_id=record_id,
            symbol=symbol,
            timestamp=timestamp,
            label=label,
            excerpt=excerpt[:1200],
        )
    )


async def load_incident_evidence(
    session: AsyncSession,
    *,
    symbol: str,
    incident_id: int,
    as_of: datetime | None = None,
) -> CurrentIncidentEvidence:
    """Retrieve all current-case evidence using SELECT statements only."""
    normalized_symbol = symbol.upper()
    incident = await session.scalar(
        select(MarketIncidentRecord).where(
            MarketIncidentRecord.id == incident_id,
            MarketIncidentRecord.exchange == "binance",
            MarketIncidentRecord.market_type == "spot",
            MarketIncidentRecord.symbol == normalized_symbol,
        )
    )
    if incident is None:
        raise IncidentNotFoundError("Incident not found.")

    now = as_of or datetime.now(UTC)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Investigation as_of must include a timezone.")

    alerts = list(
        (
            await session.scalars(
                select(MarketAlertRecord)
                .where(
                    MarketAlertRecord.incident_id == incident.id,
                    MarketAlertRecord.symbol == normalized_symbol,
                )
                .order_by(
                    MarketAlertRecord.feature_time.asc(),
                    MarketAlertRecord.id.asc(),
                )
            )
        ).all()
    )

    window_start = incident.start_time - timedelta(minutes=30)
    window_end = incident.end_time + timedelta(minutes=30)

    candles = list(
        (
            await session.scalars(
                select(Candle)
                .where(
                    Candle.exchange == "binance",
                    Candle.market_type == "spot",
                    Candle.symbol == normalized_symbol,
                    Candle.interval.in_(("1m", "5m", "15m", "1h")),
                    Candle.is_finalized.is_(True),
                    Candle.open_time >= window_start,
                    Candle.open_time < window_end,
                )
                .order_by(
                    Candle.interval.asc(),
                    Candle.open_time.asc(),
                    Candle.id.asc(),
                )
                .limit(600)
            )
        ).all()
    )

    features = list(
        (
            await session.scalars(
                select(MarketFeatureRecord)
                .where(
                    MarketFeatureRecord.exchange == "binance",
                    MarketFeatureRecord.market_type == "spot",
                    MarketFeatureRecord.symbol == normalized_symbol,
                    MarketFeatureRecord.feature_time >= window_start,
                    MarketFeatureRecord.feature_time < window_end,
                )
                .order_by(
                    MarketFeatureRecord.feature_time.asc(),
                    MarketFeatureRecord.id.asc(),
                )
                .limit(400)
            )
        ).all()
    )

    scores = list(
        (
            await session.scalars(
                select(ModelScoreRecord)
                .where(
                    ModelScoreRecord.exchange == "binance",
                    ModelScoreRecord.market_type == "spot",
                    ModelScoreRecord.symbol == normalized_symbol,
                    ModelScoreRecord.feature_time >= window_start,
                    ModelScoreRecord.feature_time < window_end,
                )
                .order_by(
                    ModelScoreRecord.feature_time.asc(),
                    ModelScoreRecord.id.asc(),
                )
                .limit(400)
            )
        ).all()
    )

    # The existing analytics service executes all market calculations in SQL.
    analytics_summary = await get_market_analytics_summary(
        session,
        normalized_symbol,
        window_start,
        window_end,
    )
    analytics_peaks = await get_market_analytics_peaks(
        session,
        normalized_symbol,
        window_start,
        window_end,
        limit=10,
    )
    outcome_analytics = await get_market_incident_outcome_analytics(
        session,
        normalized_symbol,
        window_start,
        window_end,
        severity=incident.severity,
        limit=100,
        as_of=now,
    )

    source_references: list[SourceReference] = []
    observed_facts: list[ObservedFact] = []

    incident_source = f"incident:{incident.id}"
    incident_summary = (
        f"{normalized_symbol} incident {incident.id}: {incident.severity} severity, "
        f"from {_timestamp(incident.start_time)} to {_timestamp(incident.end_time)}, "
        f"peak calibrated score {_number(incident.peak_calibrated_score)}."
    )
    _add_source(
        source_references,
        source_ref=incident_source,
        source_type="incident",
        record_id=incident.id,
        symbol=normalized_symbol,
        timestamp=incident.start_time,
        label=f"Current incident #{incident.id}",
        excerpt=incident_summary,
    )

    incident_data = {
        "id": incident.id,
        "symbol": normalized_symbol,
        "exchange": incident.exchange,
        "market_type": incident.market_type,
        "start_time": incident.start_time.isoformat(),
        "end_time": incident.end_time.isoformat(),
        "peak_alert_id": incident.peak_alert_id,
        "peak_calibrated_score": incident.peak_calibrated_score,
        "severity": incident.severity,
        "alert_count": incident.alert_count,
        "open": _number(incident.open),
        "high": _number(incident.high),
        "low": _number(incident.low),
        "close": _number(incident.close),
        "price_range": _number(incident.price_range),
        "base_volume": _number(incident.base_volume),
        "quote_volume": _number(incident.quote_volume),
        "buy_volume": _number(incident.buy_volume),
        "sell_volume": _number(incident.sell_volume),
        "trade_count": incident.trade_count,
        "candle_count": incident.candle_count,
        "peak_feature_snapshot": incident.peak_feature_snapshot or {},
        "detector_metadata": incident.detector_metadata or {},
        "outcomes": {},
    }

    observed_facts.extend(
        [
            ObservedFact(
                category="incident",
                label="Severity",
                value=incident.severity,
                source_refs=[incident_source],
            ),
            ObservedFact(
                category="incident",
                label="Incident start and end",
                value=(
                    f"{_timestamp(incident.start_time)} — "
                    f"{_timestamp(incident.end_time)}"
                ),
                source_refs=[incident_source],
            ),
            ObservedFact(
                category="incident",
                label="Peak calibrated alert score",
                value=_number(incident.peak_calibrated_score),
                source_refs=[incident_source],
            ),
            ObservedFact(
                category="incident",
                label="Linked alert count",
                value=str(incident.alert_count),
                source_refs=[incident_source],
            ),
        ]
    )

    context_fields = (
        ("open", incident.open),
        ("high", incident.high),
        ("low", incident.low),
        ("close", incident.close),
        ("price_range", incident.price_range),
        ("base_volume", incident.base_volume),
        ("quote_volume", incident.quote_volume),
        ("buy_volume", incident.buy_volume),
        ("sell_volume", incident.sell_volume),
        ("trade_count", incident.trade_count),
        ("finalized_candle_count", incident.candle_count),
    )
    for name, value in context_fields:
        if value is not None:
            observed_facts.append(
                ObservedFact(
                    category="market_context",
                    label=name.replace("_", " "),
                    value=_number(value),
                    source_refs=[incident_source],
                )
            )

    alert_data = []
    for alert in alerts:
        reference = f"alert:{alert.id}"
        _add_source(
            source_references,
            source_ref=reference,
            source_type="alert",
            record_id=alert.id,
            symbol=normalized_symbol,
            timestamp=alert.feature_time,
            label=f"Linked alert #{alert.id}",
            excerpt=(
                f"{alert.severity} alert with calibrated score "
                f"{_number(alert.calibrated_score)} and status {alert.status}."
            ),
        )
        alert_data.append(
            {
                "id": alert.id,
                "incident_id": alert.incident_id,
                "model_score_id": alert.model_score_id,
                "feature_time": alert.feature_time.isoformat(),
                "created_at": alert.created_at.isoformat(),
                "calibrated_score": alert.calibrated_score,
                "alert_threshold": alert.alert_threshold,
                "severity": alert.severity,
                "status": alert.status,
                "evidence": alert.evidence or {},
            }
        )
        observed_facts.append(
            ObservedFact(
                category="alert",
                label=f"Alert #{alert.id}",
                value=(
                    f"{alert.severity}; status={alert.status}; "
                    f"calibrated_score={_number(alert.calibrated_score)}; "
                    f"feature_time={_timestamp(alert.feature_time)}"
                ),
                source_refs=[reference],
            )
        )

    scores_data = []
    for score in scores:
        reference = f"model_score:{score.id}"
        _add_source(
            source_references,
            source_ref=reference,
            source_type="model_score",
            record_id=score.id,
            symbol=normalized_symbol,
            timestamp=score.feature_time,
            label=f"Model score #{score.id}",
            excerpt=(
                f"{score.model_name} {score.model_version} raw score "
                f"{_number(score.score)} at {_timestamp(score.feature_time)}."
            ),
        )
        scores_data.append(
            {
                "id": score.id,
                "feature_time": score.feature_time.isoformat(),
                "model_name": score.model_name,
                "model_version": score.model_version,
                "feature_version": score.feature_version,
                "score": score.score,
                "samples_seen": score.samples_seen,
                "feature_snapshot": score.feature_snapshot or {},
            }
        )
        observed_facts.append(
            ObservedFact(
                category="model_score",
                label=f"Raw anomaly score #{score.id}",
                value=(
                    f"{_number(score.score)} at "
                    f"{_timestamp(score.feature_time)}"
                ),
                source_refs=[reference],
            )
        )

    features_data = []
    feature_names = (
        "log_return_1m",
        "volatility_5m",
        "volatility_15m",
        "volatility_1h",
        "return_1h",
        "relative_volume_1m",
        "volume_imbalance_1m",
        "trade_count_ratio",
    )
    for feature in features:
        reference = f"feature:{feature.id}"
        values = {name: getattr(feature, name) for name in feature_names}
        _add_source(
            source_references,
            source_ref=reference,
            source_type="feature",
            record_id=feature.id,
            symbol=normalized_symbol,
            timestamp=feature.feature_time,
            label=f"Market feature record #{feature.id}",
            excerpt=(
                f"Persisted feature vector at {_timestamp(feature.feature_time)}: "
                + ", ".join(
                    f"{name}={_number(value)}" for name, value in values.items()
                )
            ),
        )
        features_data.append(
            {
                "id": feature.id,
                "feature_time": feature.feature_time.isoformat(),
                "feature_version": feature.feature_version,
                **values,
            }
        )

    candles_data = []
    for candle in candles:
        reference = f"candle:{candle.id}"
        _add_source(
            source_references,
            source_ref=reference,
            source_type="candle",
            record_id=candle.id,
            symbol=normalized_symbol,
            timestamp=candle.open_time,
            label=f"Finalized {candle.interval} candle #{candle.id}",
            excerpt=(
                f"{candle.interval} OHLCV at {_timestamp(candle.open_time)}: "
                f"open {_number(candle.open)}, high {_number(candle.high)}, "
                f"low {_number(candle.low)}, close {_number(candle.close)}, "
                f"base volume {_number(candle.volume)}, "
                f"quote volume {_number(candle.quote_volume)}, "
                f"trades {candle.trade_count}."
            ),
        )
        candles_data.append(
            {
                "id": candle.id,
                "interval": candle.interval,
                "open_time": candle.open_time.isoformat(),
                "close_time": candle.close_time.isoformat(),
                "open": _number(candle.open),
                "high": _number(candle.high),
                "low": _number(candle.low),
                "close": _number(candle.close),
                "volume": _number(candle.volume),
                "quote_volume": _number(candle.quote_volume),
                "buy_volume": _number(candle.buy_volume),
                "sell_volume": _number(candle.sell_volume),
                "trade_count": candle.trade_count,
            }
        )

    for horizon in ("5m", "15m", "1h"):
        outcome_return = getattr(incident, f"outcome_{horizon}_return")
        outcome_price = getattr(incident, f"outcome_{horizon}_price")
        outcome_time = getattr(incident, f"outcome_{horizon}_time")
        if outcome_time is not None and outcome_time <= now:
            incident_data["outcomes"][horizon] = {
                "return": outcome_return,
                "price": _number(outcome_price),
                "time": outcome_time.isoformat(),
            }
            if outcome_return is not None:
                observed_facts.append(
                    ObservedFact(
                        category="post_incident_outcome",
                        label=f"Persisted {horizon} outcome return",
                        value=_number(outcome_return),
                        source_refs=[incident_source],
                    )
                )

    analytics_data = {
        "summary": analytics_summary.model_dump(mode="json"),
        "peaks": analytics_peaks.model_dump(mode="json"),
        "incident_outcomes": outcome_analytics.model_dump(mode="json"),
    }
    for key, data in analytics_data.items():
        reference = f"analytics:{key}:{incident.id}"
        _add_source(
            source_references,
            source_ref=reference,
            source_type="analytics",
            record_id=None,
            symbol=normalized_symbol,
            timestamp=window_end,
            label=f"PostgreSQL analytics: {key.replace('_', ' ')}",
            excerpt=str(data)[:1200],
        )

    # Numerical aggregate values are surfaced only from the existing SQL
    # analytics result, never calculated by the analyst or the LLM.
    if analytics_summary.return_pct is not None:
        observed_facts.append(
            ObservedFact(
                category="price_action",
                label="Window return percentage",
                value=_number(analytics_summary.return_pct),
                source_refs=[f"analytics:summary:{incident.id}"],
            )
        )
    if analytics_summary.max_drawdown_pct is not None:
        observed_facts.append(
            ObservedFact(
                category="price_action",
                label="Window maximum drawdown percentage",
                value=_number(analytics_summary.max_drawdown_pct),
                source_refs=[f"analytics:summary:{incident.id}"],
            )
        )
    for peak in analytics_peaks.feature_peaks:
        if peak.value is not None and peak.source_record_id is not None:
            observed_facts.append(
                ObservedFact(
                    category="feature_peak",
                    label=peak.metric,
                    value=_number(peak.value),
                    source_refs=[
                        f"feature:{peak.source_record_id}",
                        f"analytics:peaks:{incident.id}",
                    ],
                )
            )

    missing_evidence = []
    if not alerts:
        missing_evidence.append("No linked alert records were found.")
    if not candles:
        missing_evidence.append(
            "No finalized candles were found in the incident context window."
        )
    if not features:
        missing_evidence.append(
            "No persisted feature vectors were found in the incident context window."
        )
    if not scores:
        missing_evidence.append(
            "No persisted anomaly-score records were found in the incident context window."
        )
    if analytics_summary.price_action_sample_count == 0:
        missing_evidence.append(
            "No finalized one-minute price-action sample was available for analytics."
        )

    package = {
        "symbol": normalized_symbol,
        "incident_id": incident.id,
        "question_context": {
            "incident_start_time": incident.start_time.isoformat(),
            "incident_end_time": incident.end_time.isoformat(),
            "evidence_window_start": window_start.isoformat(),
            "evidence_window_end": window_end.isoformat(),
            "as_of": now.isoformat(),
        },
        "incident": incident_data,
        "linked_alerts": alert_data,
        "market_features": features_data,
        "model_scores": scores_data,
        "finalized_candles": candles_data,
        "postgresql_analytics": analytics_data,
        "evidence_availability": {
            "alerts": len(alerts),
            "candles": len(candles),
            "features": len(features),
            "model_scores": len(scores),
        },
    }

    return CurrentIncidentEvidence(
        incident_start_time=incident.start_time,
        package=package,
        source_references=source_references,
        observed_facts=observed_facts,
        missing_evidence=missing_evidence,
    )
