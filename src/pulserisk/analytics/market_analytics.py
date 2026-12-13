"""Deterministic historical market analytics computed inside PostgreSQL.

This module intentionally returns database aggregate results without computing
financial metrics in Python. Python only validates inputs and shapes DB values
into response contracts.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Float, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from pulserisk.analytics.schemas import (
    AnalyticsPeak,
    AnalyticsSampleCounts,
    IncidentOutcomeStatistics,
    IncidentRanking,
    MarketAnalyticsPeaks,
    MarketAnalyticsSummary,
    MarketIncidentOutcomeAnalytics,
)
from pulserisk.storage.models import (
    Candle,
    MarketAlertRecord,
    MarketFeatureRecord,
    MarketIncidentRecord,
    ModelScoreRecord,
)

SEVERITIES = ("medium", "high", "critical")
OUTCOME_HORIZONS = (
    ("5m", timedelta(minutes=5)),
    ("15m", timedelta(minutes=15)),
    ("1h", timedelta(hours=1)),
)


def validate_analytics_window(
    start_time: datetime,
    end_time: datetime,
) -> None:
    """Validate a timezone-aware, half-open analytics window."""
    for name, value in (("start_time", start_time), ("end_time", end_time)):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must include a timezone.")
    if start_time >= end_time:
        raise ValueError("start_time must be earlier than end_time.")


def _window_filters(
    model: Any,
    symbol: str,
    timestamp_column: ColumnElement,
    start_time: datetime,
    end_time: datetime,
) -> tuple[ColumnElement[bool], ...]:
    return (
        model.exchange == "binance",
        model.market_type == "spot",
        model.symbol == symbol.upper(),
        timestamp_column >= start_time,
        timestamp_column < end_time,
    )


async def _count(
    session: AsyncSession,
    model: Any,
    filters: tuple[ColumnElement[bool], ...],
) -> int:
    value = await session.scalar(
        select(func.count()).select_from(model).where(*filters)
    )
    return int(value or 0)


def _as_float(value: Any) -> float | None:
    return float(value) if value is not None else None


async def _ordered_candle_source(
    session: AsyncSession,
    filters: tuple[ColumnElement[bool], ...],
    column: ColumnElement,
    *,
    descending: bool,
):
    ordering = column.desc() if descending else column.asc()
    statement = (
        select(Candle.id, Candle.open_time, column)
        .where(*filters)
        .order_by(ordering, Candle.open_time.asc(), Candle.id.asc())
        .limit(1)
    )
    return (await session.execute(statement)).one_or_none()


async def get_market_analytics_summary(
    session: AsyncSession,
    symbol: str,
    start_time: datetime,
    end_time: datetime,
) -> MarketAnalyticsSummary:
    """Summarize price action and source-table sample counts for a time window."""
    validate_analytics_window(start_time, end_time)
    normalized_symbol = symbol.upper()
    candle_filters = (
        *_window_filters(
            Candle,
            normalized_symbol,
            Candle.open_time,
            start_time,
            end_time,
        ),
        Candle.interval == "1m",
        Candle.is_finalized.is_(True),
    )

    candle_count = await _count(session, Candle, candle_filters)
    feature_count = await _count(
        session,
        MarketFeatureRecord,
        _window_filters(
            MarketFeatureRecord,
            normalized_symbol,
            MarketFeatureRecord.feature_time,
            start_time,
            end_time,
        ),
    )
    score_count = await _count(
        session,
        ModelScoreRecord,
        _window_filters(
            ModelScoreRecord,
            normalized_symbol,
            ModelScoreRecord.feature_time,
            start_time,
            end_time,
        ),
    )
    alert_count = await _count(
        session,
        MarketAlertRecord,
        (
            MarketAlertRecord.symbol == normalized_symbol,
            MarketAlertRecord.feature_time >= start_time,
            MarketAlertRecord.feature_time < end_time,
        ),
    )
    incident_count = await _count(
        session,
        MarketIncidentRecord,
        _window_filters(
            MarketIncidentRecord,
            normalized_symbol,
            MarketIncidentRecord.start_time,
            start_time,
            end_time,
        ),
    )

    base_query = select(
        func.count(Candle.id),
        func.max(Candle.high),
        func.min(Candle.low),
        func.sum(Candle.volume),
        func.sum(Candle.quote_volume),
        func.sum(Candle.trade_count),
        (func.max(Candle.high) - func.min(Candle.low)).label("price_range"),
    ).where(*candle_filters)
    aggregate = (await session.execute(base_query)).one()

    first_statement = (
        select(Candle.id, Candle.open_time, Candle.open)
        .where(*candle_filters)
        .order_by(Candle.open_time.asc(), Candle.id.asc())
        .limit(1)
    )
    last_statement = (
        select(Candle.id, Candle.open_time, Candle.close)
        .where(*candle_filters)
        .order_by(Candle.open_time.desc(), Candle.id.desc())
        .limit(1)
    )
    first = (await session.execute(first_statement)).one_or_none()
    last = (await session.execute(last_statement)).one_or_none()
    high_source = await _ordered_candle_source(
        session, candle_filters, Candle.high, descending=True
    )
    low_source = await _ordered_candle_source(
        session, candle_filters, Candle.low, descending=False
    )

    first_open = (
        select(Candle.open)
        .where(*candle_filters)
        .order_by(Candle.open_time.asc(), Candle.id.asc())
        .limit(1)
        .correlate(None)
        .scalar_subquery()
    )
    last_close = (
        select(Candle.close)
        .where(*candle_filters)
        .order_by(Candle.open_time.desc(), Candle.id.desc())
        .limit(1)
        .correlate(None)
        .scalar_subquery()
    )
    range_pct_expression = (
        (func.max(Candle.high) - func.min(Candle.low))
        / func.nullif(first_open, 0)
        * 100.0
    )
    return_pct_expression = (
        (last_close / func.nullif(first_open, 0) - 1.0) * 100.0
    )
    range_query = select(
        range_pct_expression.label("range_pct"),
        return_pct_expression.label("return_pct"),
    ).where(*candle_filters)
    ranges = (await session.execute(range_query)).one()

    ordered = (
        select(
            Candle.id.label("candle_id"),
            Candle.open_time.label("open_time"),
            Candle.close.label("close"),
            func.max(Candle.high)
            .over(
                order_by=(Candle.open_time.asc(), Candle.id.asc()),
                rows=(None, 0),
            )
            .label("running_peak"),
        )
        .where(*candle_filters)
        .subquery()
    )
    drawdown_pct = (
        (ordered.c.running_peak - ordered.c.close)
        / func.nullif(ordered.c.running_peak, 0)
        * 100.0
    )
    drawdown_statement = (
        select(ordered.c.candle_id, ordered.c.open_time, drawdown_pct.label("value"))
        .order_by(
            drawdown_pct.desc(),
            ordered.c.open_time.asc(),
            ordered.c.candle_id.asc(),
        )
        .limit(1)
    )
    drawdown = (await session.execute(drawdown_statement)).one_or_none()

    swing_pct_expression = (
        (Candle.high - Candle.low) / func.nullif(Candle.open, 0) * 100.0
    )
    swing_statement = (
        select(Candle.id, Candle.open_time, swing_pct_expression.label("value"))
        .where(*candle_filters)
        .order_by(
            swing_pct_expression.desc(),
            Candle.open_time.asc(),
            Candle.id.asc(),
        )
        .limit(1)
    )
    swing = (await session.execute(swing_statement)).one_or_none()

    source_id_rows = list(
        (
            await session.scalars(
                select(Candle.id)
                .where(*candle_filters)
                .order_by(Candle.open_time.asc(), Candle.id.asc())
                .limit(1001)
            )
        ).all()
    )

    return MarketAnalyticsSummary(
        symbol=normalized_symbol,
        start_time=start_time,
        end_time=end_time,
        sample_counts=AnalyticsSampleCounts(
            candles=candle_count,
            features=feature_count,
            model_scores=score_count,
            alerts=alert_count,
            incidents=incident_count,
        ),
        price_action_sample_count=int(aggregate[0] or 0),
        first_candle_id=first.id if first else None,
        first_candle_time=first.open_time if first else None,
        open=_as_float(first.open) if first else None,
        last_candle_id=last.id if last else None,
        last_candle_time=last.open_time if last else None,
        close=_as_float(last.close) if last else None,
        high=_as_float(aggregate[1]),
        high_candle_id=high_source.id if high_source else None,
        high_time=high_source.open_time if high_source else None,
        low=_as_float(aggregate[2]),
        low_candle_id=low_source.id if low_source else None,
        low_time=low_source.open_time if low_source else None,
        price_range=_as_float(aggregate[6]),
        return_pct=_as_float(ranges.return_pct),
        range_pct=_as_float(ranges.range_pct),
        max_drawdown_pct=_as_float(drawdown.value) if drawdown else None,
        max_drawdown_candle_id=drawdown.candle_id if drawdown else None,
        max_drawdown_time=drawdown.open_time if drawdown else None,
        max_swing_pct=_as_float(swing.value) if swing else None,
        max_swing_candle_id=swing.id if swing else None,
        max_swing_time=swing.open_time if swing else None,
        base_volume=_as_float(aggregate[3]),
        quote_volume=_as_float(aggregate[4]),
        trade_count=int(aggregate[5]) if aggregate[5] is not None else None,
        source_candle_ids=[int(item) for item in source_id_rows[:1000]],
        source_candle_ids_truncated=len(source_id_rows) > 1000,
    )


async def _feature_peak(
    session: AsyncSession,
    symbol: str,
    start_time: datetime,
    end_time: datetime,
    metric: str,
) -> AnalyticsPeak:
    column = getattr(MarketFeatureRecord, metric)
    filters = _window_filters(
        MarketFeatureRecord,
        symbol,
        MarketFeatureRecord.feature_time,
        start_time,
        end_time,
    )
    sample_count = await _count(session, MarketFeatureRecord, filters)
    statement = (
        select(MarketFeatureRecord.id, MarketFeatureRecord.feature_time, column)
        .where(*filters)
        .order_by(
            column.desc(),
            MarketFeatureRecord.feature_time.asc(),
            MarketFeatureRecord.id.asc(),
        )
        .limit(1)
    )
    row = (await session.execute(statement)).one_or_none()
    return AnalyticsPeak(
        metric=metric,
        source_table="market_features",
        source_record_id=row.id if row else None,
        timestamp=row.feature_time if row else None,
        value=_as_float(row[2]) if row else None,
        sample_count=sample_count,
    )


async def _single_peak(
    session: AsyncSession,
    *,
    model: Any,
    timestamp_column: ColumnElement,
    value_column: ColumnElement,
    symbol: str,
    start_time: datetime,
    end_time: datetime,
    source_table: str,
    metric: str,
    extra_filters: tuple[ColumnElement[bool], ...] = (),
) -> AnalyticsPeak:
    filters = [
        model.symbol == symbol,
        timestamp_column >= start_time,
        timestamp_column < end_time,
    ]
    if hasattr(model, "exchange"):
        filters.extend(
            (model.exchange == "binance", model.market_type == "spot")
        )
    filters.extend(extra_filters)
    sample_count = await _count(session, model, filters)
    statement = (
        select(model.id, timestamp_column, value_column)
        .where(*filters)
        .order_by(
            value_column.desc(),
            timestamp_column.asc(),
            model.id.asc(),
        )
        .limit(1)
    )
    row = (await session.execute(statement)).one_or_none()
    return AnalyticsPeak(
        metric=metric,
        source_table=source_table,
        source_record_id=row.id if row else None,
        timestamp=row[1] if row else None,
        value=_as_float(row[2]) if row else None,
        sample_count=sample_count,
    )


async def _incident_ranking(
    session: AsyncSession,
    *,
    symbol: str,
    start_time: datetime,
    end_time: datetime,
    limit: int,
    metric: str,
) -> list[IncidentRanking]:
    filters = _window_filters(
        MarketIncidentRecord,
        symbol,
        MarketIncidentRecord.start_time,
        start_time,
        end_time,
    )

    if metric == "volume_expansion":
        value = cast(
            MarketIncidentRecord.peak_feature_snapshot["relative_volume_1m"].astext,
            Float,
        )
        filters = (*filters, value.is_not(None))
        ordering = value.desc()
    elif metric == "peak_calibrated_score":
        value = MarketIncidentRecord.peak_calibrated_score
        ordering = value.desc()
    elif metric == "duration_seconds":
        value = func.extract(
            "epoch",
            MarketIncidentRecord.end_time - MarketIncidentRecord.start_time,
        )
        ordering = value.desc()
    else:
        raise ValueError(f"Unsupported incident ranking metric: {metric}")

    statement = (
        select(
            MarketIncidentRecord.id,
            MarketIncidentRecord.symbol,
            MarketIncidentRecord.start_time,
            MarketIncidentRecord.end_time,
            MarketIncidentRecord.severity,
            value.label("value"),
        )
        .where(*filters)
        .order_by(
            ordering,
            MarketIncidentRecord.start_time.asc(),
            MarketIncidentRecord.id.asc(),
        )
        .limit(limit)
    )
    rows = (await session.execute(statement)).all()
    return [
        IncidentRanking(
            rank=index,
            incident_id=row.id,
            symbol=row.symbol,
            start_time=row.start_time,
            end_time=row.end_time,
            severity=row.severity,
            value=float(row.value),
        )
        for index, row in enumerate(rows, start=1)
    ]


async def get_market_analytics_peaks(
    session: AsyncSession,
    symbol: str,
    start_time: datetime,
    end_time: datetime,
    *,
    limit: int = 10,
) -> MarketAnalyticsPeaks:
    """Return exact feature/score/alert peaks and incident rankings."""
    validate_analytics_window(start_time, end_time)
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100.")

    normalized_symbol = symbol.upper()
    feature_peaks = []
    for metric in (
        "volatility_5m",
        "volatility_15m",
        "volatility_1h",
        "relative_volume_1m",
        "trade_count_ratio",
    ):
        feature_peaks.append(
            await _feature_peak(
                session,
                normalized_symbol,
                start_time,
                end_time,
                metric,
            )
        )

    raw_score_peak = await _single_peak(
        session,
        model=ModelScoreRecord,
        timestamp_column=ModelScoreRecord.feature_time,
        value_column=ModelScoreRecord.score,
        symbol=normalized_symbol,
        start_time=start_time,
        end_time=end_time,
        source_table="model_scores",
        metric="raw_anomaly_score",
    )
    alert_peak = await _single_peak(
        session,
        model=MarketAlertRecord,
        timestamp_column=MarketAlertRecord.feature_time,
        value_column=MarketAlertRecord.calibrated_score,
        symbol=normalized_symbol,
        start_time=start_time,
        end_time=end_time,
        source_table="market_alerts",
        metric="calibrated_alert_score",
    )

    rankings = {}
    for metric in (
        "volume_expansion",
        "peak_calibrated_score",
        "duration_seconds",
    ):
        rankings[metric] = await _incident_ranking(
            session,
            symbol=normalized_symbol,
            start_time=start_time,
            end_time=end_time,
            limit=limit,
            metric=metric,
        )

    incident_sample_count = await _count(
        session,
        MarketIncidentRecord,
        _window_filters(
            MarketIncidentRecord,
            normalized_symbol,
            MarketIncidentRecord.start_time,
            start_time,
            end_time,
        ),
    )
    return MarketAnalyticsPeaks(
        symbol=normalized_symbol,
        start_time=start_time,
        end_time=end_time,
        incident_sample_count=incident_sample_count,
        ranking_limit=limit,
        feature_peaks=feature_peaks,
        raw_score_peak=raw_score_peak,
        calibrated_alert_peak=alert_peak,
        incident_rankings=rankings,
    )


async def get_market_incident_outcome_analytics(
    session: AsyncSession,
    symbol: str,
    start_time: datetime,
    end_time: datetime,
    *,
    severity: str | None = None,
    limit: int = 500,
    as_of: datetime | None = None,
) -> MarketIncidentOutcomeAnalytics:
    """Aggregate elapsed persisted outcomes by incident severity and horizon.

    PostgreSQL computes AVG, percentile_cont median, MIN, MAX and COUNT. Source
    incident IDs are returned in deterministic ID order, bounded by limit.
    """
    validate_analytics_window(start_time, end_time)
    if severity is not None and severity not in SEVERITIES:
        raise ValueError("severity must be medium, high, or critical.")
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000.")

    timestamp = as_of or datetime.now(UTC)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("as_of must include a timezone.")

    normalized_symbol = symbol.upper()
    selected_severities = (severity,) if severity else SEVERITIES
    groups: list[IncidentOutcomeStatistics] = []

    for selected_severity in selected_severities:
        for horizon, duration in OUTCOME_HORIZONS:
            return_column = getattr(
                MarketIncidentRecord,
                f"outcome_{horizon}_return",
            )
            outcome_time_column = getattr(
                MarketIncidentRecord,
                f"outcome_{horizon}_time",
            )
            filters = (
                MarketIncidentRecord.exchange == "binance",
                MarketIncidentRecord.market_type == "spot",
                MarketIncidentRecord.symbol == normalized_symbol,
                MarketIncidentRecord.start_time >= start_time,
                MarketIncidentRecord.start_time < end_time,
                MarketIncidentRecord.severity == selected_severity,
                return_column.is_not(None),
                outcome_time_column.is_not(None),
                outcome_time_column <= timestamp,
                MarketIncidentRecord.end_time <= timestamp - duration,
            )
            statement = (
                select(
                    func.count(MarketIncidentRecord.id).label("sample_count"),
                    func.avg(return_column).label("average_return"),
                    func.percentile_cont(0.5)
                    .within_group(return_column.asc())
                    .label("median_return"),
                    func.min(return_column).label("minimum_return"),
                    func.max(return_column).label("maximum_return"),
                )
                .where(*filters)
            )
            aggregate = (await session.execute(statement)).one()
            id_statement = (
                select(MarketIncidentRecord.id)
                .where(*filters)
                .order_by(MarketIncidentRecord.id.asc())
                .limit(limit + 1)
            )
            ids = list((await session.scalars(id_statement)).all())
            groups.append(
                IncidentOutcomeStatistics(
                    severity=selected_severity,
                    horizon=horizon,
                    sample_count=int(aggregate.sample_count or 0),
                    average_return=_as_float(aggregate.average_return),
                    median_return=_as_float(aggregate.median_return),
                    minimum_return=_as_float(aggregate.minimum_return),
                    maximum_return=_as_float(aggregate.maximum_return),
                    source_incident_ids=[int(item) for item in ids[:limit]],
                    source_record_ids_truncated=len(ids) > limit,
                )
            )

    return MarketIncidentOutcomeAnalytics(
        symbol=normalized_symbol,
        start_time=start_time,
        end_time=end_time,
        as_of=timestamp,
        severity_filter=severity,
        groups=groups,
    )
