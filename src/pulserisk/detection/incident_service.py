"""Persist grouped alert episodes and enrich them with finalized market data."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.detection.incidents import (
    AlertObservation,
    IncidentEpisode,
    group_alerts_into_incidents,
)
from pulserisk.storage.incident_repository import create_market_incident
from pulserisk.storage.models import (
    Candle,
    MarketAlertRecord,
    MarketIncidentRecord,
    ModelScoreRecord,
)

DEFAULT_MAX_GAP = timedelta(minutes=5)
OUTCOME_HORIZONS = (
    ("5m", timedelta(minutes=5)),
    ("15m", timedelta(minutes=15)),
    ("1h", timedelta(hours=1)),
)


def _aware_now(value: datetime | None) -> datetime:
    timestamp = value or datetime.now(UTC)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("Incident outcome timestamp must be timezone-aware.")
    return timestamp


async def _market_context(
    session: AsyncSession,
    episode: IncidentEpisode,
) -> list[Candle]:
    # feature_time represents the close boundary of its source 1m candle.
    candle_start = episode.start_time - timedelta(minutes=1)
    candle_end = episode.end_time - timedelta(minutes=1)
    statement = (
        select(Candle)
        .where(
            Candle.exchange == "binance",
            Candle.market_type == "spot",
            Candle.symbol == episode.symbol,
            Candle.interval == "1m",
            Candle.is_finalized.is_(True),
            Candle.open_time >= candle_start,
            Candle.open_time <= candle_end,
        )
        .order_by(Candle.open_time.asc())
    )
    result = await session.scalars(statement)
    return list(result.all())


async def _enrich_peak_alert(
    session: AsyncSession,
    incident: MarketIncidentRecord,
    peak_alert: MarketAlertRecord,
) -> None:
    score = await session.scalar(
        select(ModelScoreRecord).where(
            ModelScoreRecord.id == peak_alert.model_score_id
        )
    )
    evidence = peak_alert.evidence or {}
    incident.peak_feature_snapshot = dict(
        score.feature_snapshot
        if score is not None
        else evidence.get("features", {})
    )
    if score is not None:
        detector_metadata = {
            "model_name": score.model_name,
            "model_version": score.model_version,
            "feature_version": score.feature_version,
            "raw_score": float(score.score),
            "samples_seen": score.samples_seen,
            "model_parameters": dict(score.model_parameters),
        }
    else:
        detector_metadata = {
            "model_name": evidence.get("model_name"),
            "model_version": evidence.get("model_version"),
            "feature_version": evidence.get("feature_version"),
            "raw_score": evidence.get("raw_score"),
            "samples_seen": evidence.get("samples_seen"),
            "model_parameters": {},
        }
    detector_metadata["alert_threshold"] = float(peak_alert.alert_threshold)
    incident.detector_metadata = detector_metadata


async def _refresh_one_incident_outcomes(
    session: AsyncSession,
    incident: MarketIncidentRecord,
    *,
    as_of: datetime,
) -> None:
    if incident.close is None or incident.close <= 0:
        return

    for suffix, horizon in OUTCOME_HORIZONS:
        return_field = f"outcome_{suffix}_return"
        price_field = f"outcome_{suffix}_price"
        time_field = f"outcome_{suffix}_time"

        # Outcomes are immutable once recorded and are never calculated early.
        if getattr(incident, return_field) is not None:
            continue

        target_time = incident.end_time + horizon
        if as_of < target_time:
            continue

        target_open_time = target_time - timedelta(minutes=1)
        statement = select(Candle).where(
            Candle.exchange == incident.exchange,
            Candle.market_type == incident.market_type,
            Candle.symbol == incident.symbol,
            Candle.interval == "1m",
            Candle.open_time == target_open_time,
            Candle.is_finalized.is_(True),
        )
        outcome_candle = await session.scalar(statement)
        if outcome_candle is None:
            continue

        baseline = Decimal(incident.close)
        outcome_price = Decimal(outcome_candle.close)
        if baseline <= 0:
            continue

        setattr(
            incident,
            return_field,
            float((outcome_price - baseline) / baseline),
        )
        setattr(incident, price_field, outcome_price)
        setattr(incident, time_field, target_time)


async def refresh_market_incident_outcomes(
    session: AsyncSession,
    symbol: str,
    *,
    as_of: datetime | None = None,
) -> int:
    """Persist any now-available post-event outcomes for a market."""
    timestamp = _aware_now(as_of)
    statement = select(MarketIncidentRecord).where(
        MarketIncidentRecord.symbol == symbol.upper()
    )
    result = await session.scalars(statement)
    incidents = list(result.all())
    for incident in incidents:
        await _refresh_one_incident_outcomes(
            session,
            incident,
            as_of=timestamp,
        )
    await session.flush()
    return len(incidents)


async def sync_market_incidents(
    session: AsyncSession,
    symbol: str,
    *,
    max_gap: timedelta = DEFAULT_MAX_GAP,
    as_of: datetime | None = None,
) -> list[MarketIncidentRecord]:
    """Idempotently persist grouped alerts and enrich their incident records.

    The caller controls the transaction. Existing alert-to-incident links are
    reused, so a new alert inside the configured gap extends the existing
    episode rather than creating a duplicate record.
    """
    if not isinstance(max_gap, timedelta):
        raise TypeError("Maximum alert gap must be a timedelta.")
    if max_gap < timedelta(0):
        raise ValueError("Maximum alert gap cannot be negative.")

    normalized_symbol = symbol.upper()
    # Serialize syncs for a symbol when the detection worker and API reconcile
    # incidents concurrently; the lock is held until the caller commits.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
        {"lock_key": f"pulserisk:incidents:{normalized_symbol}"},
    )
    alert_statement = (
        select(MarketAlertRecord)
        .where(MarketAlertRecord.symbol == normalized_symbol)
        .order_by(MarketAlertRecord.feature_time.asc(), MarketAlertRecord.id.asc())
    )
    alert_result = await session.scalars(alert_statement)
    alerts = list(alert_result.all())
    if not alerts:
        return []

    observations = [
        AlertObservation(
            alert_id=alert.id,
            symbol=alert.symbol,
            feature_time=alert.feature_time,
            calibrated_score=alert.calibrated_score,
            severity=alert.severity,
        )
        for alert in alerts
    ]
    episodes = group_alerts_into_incidents(observations, max_gap=max_gap)

    existing_result = await session.scalars(
        select(MarketIncidentRecord)
        .where(MarketIncidentRecord.symbol == normalized_symbol)
        .order_by(MarketIncidentRecord.start_time.asc(), MarketIncidentRecord.id.asc())
    )
    existing = list(existing_result.all())
    existing_by_id = {item.id: item for item in existing}
    alerts_by_id = {item.id: item for item in alerts}
    used_incident_ids: set[int] = set()
    persisted: list[MarketIncidentRecord] = []

    for episode in episodes:
        episode_alerts = [alerts_by_id[alert_id] for alert_id in episode.alert_ids]
        linked_ids = {
            alert.incident_id
            for alert in episode_alerts
            if alert.incident_id is not None
        }
        linked = [
            existing_by_id[item_id]
            for item_id in linked_ids
            if item_id in existing_by_id and item_id not in used_incident_ids
        ]
        incident = min(linked, key=lambda item: item.id) if linked else None

        # If none of the alerts has a link yet, reuse a recent episode whose
        # last alert is no more than max_gap before this episode begins.
        if incident is None:
            recent = [
                item
                for item in existing
                if item.id not in used_incident_ids
                and item.end_time <= episode.start_time
                and episode.start_time - item.end_time <= max_gap
            ]
            if recent:
                incident = max(recent, key=lambda item: (item.end_time, item.id))

        if incident is None:
            incident = await create_market_incident(
                session,
                exchange="binance",
                market_type="spot",
                symbol=episode.symbol,
                start_time=episode.start_time,
                end_time=episode.end_time,
                peak_alert_id=episode.peak_alert_id,
                peak_calibrated_score=episode.peak_calibrated_score,
                severity=episode.severity,
                alert_count=episode.alert_count,
                peak_feature_snapshot={},
                detector_metadata={},
            )
            existing.append(incident)
            existing_by_id[incident.id] = incident
        else:
            # Coalesce any previously separate persisted rows that now fall
            # into this same episode (for example after a wider max_gap).
            for duplicate in linked:
                if duplicate.id == incident.id:
                    continue
                for alert in episode_alerts:
                    if alert.incident_id == duplicate.id:
                        alert.incident_id = incident.id
                await session.delete(duplicate)
                existing_by_id.pop(duplicate.id, None)
                if duplicate in existing:
                    existing.remove(duplicate)

            incident.start_time = episode.start_time
            incident.end_time = episode.end_time
            incident.peak_alert_id = episode.peak_alert_id
            incident.peak_calibrated_score = episode.peak_calibrated_score
            incident.severity = episode.severity
            incident.alert_count = episode.alert_count

        for alert in episode_alerts:
            alert.incident_id = incident.id

        incident.start_time = episode.start_time
        incident.end_time = episode.end_time
        incident.peak_alert_id = episode.peak_alert_id
        incident.peak_calibrated_score = episode.peak_calibrated_score
        incident.severity = episode.severity
        incident.alert_count = episode.alert_count

        candles = await _market_context(session, episode)
        if candles:
            incident.open = candles[0].open
            incident.high = max(item.high for item in candles)
            incident.low = min(item.low for item in candles)
            incident.close = candles[-1].close
            incident.price_range = incident.high - incident.low
            incident.base_volume = sum((item.volume for item in candles), Decimal(0))
            incident.quote_volume = sum(
                (item.quote_volume for item in candles),
                Decimal(0),
            )
            incident.buy_volume = sum(
                (item.buy_volume for item in candles),
                Decimal(0),
            )
            incident.sell_volume = sum(
                (item.sell_volume for item in candles),
                Decimal(0),
            )
            incident.trade_count = sum(item.trade_count for item in candles)
            incident.candle_count = len(candles)

        peak_alert = alerts_by_id[episode.peak_alert_id]
        await _enrich_peak_alert(session, incident, peak_alert)
        used_incident_ids.add(incident.id)
        persisted.append(incident)

    await session.flush()
    timestamp = _aware_now(as_of)
    for incident in persisted:
        await _refresh_one_incident_outcomes(
            session,
            incident,
            as_of=timestamp,
        )
    await session.flush()

    return sorted(
        persisted,
        key=lambda item: (item.start_time, item.symbol, item.id),
    )
