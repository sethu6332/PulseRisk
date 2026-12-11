from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from pulserisk.detection.incident_service import (
    refresh_market_incident_outcomes,
    sync_market_incidents,
)
from pulserisk.storage.database import SessionFactory
from pulserisk.storage.models import Candle, MarketAlertRecord, ModelScoreRecord

SYMBOL = "INCIDENTINTELUSDT"
BASE = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


async def add_alert(
    session,
    *,
    minute=0,
    calibrated_score=0.995,
    severity="high",
    feature_snapshot=None,
):
    feature_time = BASE + timedelta(minutes=minute)
    score = ModelScoreRecord(
        exchange="binance",
        market_type="spot",
        symbol=SYMBOL,
        feature_time=feature_time,
        model_name="online_iforest",
        model_version="1.0",
        feature_version="v1",
        score=0.35 + minute / 1000,
        samples_seen=300 + minute,
        feature_snapshot=feature_snapshot or {"minute": minute},
        model_parameters={"trees": 100},
    )
    session.add(score)
    await session.flush()

    alert = MarketAlertRecord(
        model_score_id=score.id,
        symbol=SYMBOL,
        feature_time=feature_time,
        calibrated_score=calibrated_score,
        alert_threshold=0.99,
        severity=severity,
        status="open",
        evidence={
            "raw_score": score.score,
            "samples_seen": score.samples_seen,
            "features": feature_snapshot or {"minute": minute},
        },
    )
    session.add(alert)
    await session.flush()
    return alert


def add_candle(
    session,
    event_time,
    *,
    open_price="100",
    high="110",
    low="95",
    close="105",
    volume="5",
    quote_volume="500",
    buy_volume="3",
    sell_volume="2",
    trade_count=10,
    finalized=True,
):
    open_time = event_time - timedelta(minutes=1)
    candle = Candle(
        exchange="binance",
        market_type="spot",
        symbol=SYMBOL,
        interval="1m",
        open_time=open_time,
        close_time=event_time - timedelta(milliseconds=1),
        open=Decimal(open_price),
        high=Decimal(high),
        low=Decimal(low),
        close=Decimal(close),
        volume=Decimal(volume),
        quote_volume=Decimal(quote_volume),
        buy_volume=Decimal(buy_volume),
        sell_volume=Decimal(sell_volume),
        trade_count=trade_count,
        is_finalized=finalized,
    )
    session.add(candle)
    return candle


@pytest.mark.asyncio
async def test_sync_creates_enriched_incident_and_links_alerts():
    async with SessionFactory() as session:
        try:
            first_alert = await add_alert(
                session,
                minute=0,
                calibrated_score=0.994,
                severity="medium",
                feature_snapshot={"return_1h": 0.01},
            )
            peak_alert = await add_alert(
                session,
                minute=3,
                calibrated_score=0.999,
                severity="critical",
                feature_snapshot={"return_1h": 0.03},
            )
            add_candle(
                session,
                BASE,
                open_price="100",
                high="108",
                low="98",
                close="104",
                volume="2",
                quote_volume="200",
                buy_volume="1.2",
                sell_volume="0.8",
                trade_count=12,
            )
            add_candle(
                session,
                BASE + timedelta(minutes=3),
                open_price="104",
                high="112",
                low="97",
                close="109",
                volume="3",
                quote_volume="300",
                buy_volume="1.8",
                sell_volume="1.2",
                trade_count=18,
            )
            await session.flush()

            incidents = await sync_market_incidents(
                session,
                SYMBOL,
                as_of=BASE + timedelta(minutes=4),
            )

            assert len(incidents) == 1
            incident = incidents[0]
            assert incident.start_time == BASE
            assert incident.end_time == BASE + timedelta(minutes=3)
            assert incident.peak_alert_id == peak_alert.id
            assert incident.peak_calibrated_score == pytest.approx(0.999)
            assert incident.severity == "critical"
            assert incident.alert_count == 2
            assert incident.open == Decimal("100")
            assert incident.high == Decimal("112")
            assert incident.low == Decimal("97")
            assert incident.close == Decimal("109")
            assert incident.price_range == Decimal("15")
            assert incident.base_volume == Decimal("5")
            assert incident.quote_volume == Decimal("500")
            assert incident.buy_volume == Decimal("3.0")
            assert incident.sell_volume == Decimal("2.0")
            assert incident.trade_count == 30
            assert incident.candle_count == 2
            assert incident.peak_feature_snapshot == {"return_1h": 0.03}
            assert incident.detector_metadata["model_name"] == "online_iforest"
            assert incident.detector_metadata["model_version"] == "1.0"
            assert incident.detector_metadata["samples_seen"] == 303
            assert first_alert.incident_id == incident.id
            assert peak_alert.incident_id == incident.id
        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_new_nearby_alert_merges_into_existing_persisted_episode():
    async with SessionFactory() as session:
        try:
            first_alert = await add_alert(session, minute=0, calibrated_score=0.995)
            add_candle(session, BASE, close="101")
            await session.flush()

            first_sync = await sync_market_incidents(session, SYMBOL)
            incident_id = first_sync[0].id

            second_alert = await add_alert(
                session,
                minute=4,
                calibrated_score=0.999,
                severity="critical",
            )
            add_candle(
                session,
                BASE + timedelta(minutes=4),
                open_price="101",
                close="103",
            )
            await session.flush()

            merged = await sync_market_incidents(session, SYMBOL)
            repeated = await sync_market_incidents(session, SYMBOL)

            assert len(merged) == 1
            assert len(repeated) == 1
            assert merged[0].id == incident_id
            assert repeated[0].id == incident_id
            assert merged[0].alert_count == 2
            assert merged[0].end_time == BASE + timedelta(minutes=4)
            assert merged[0].peak_alert_id == second_alert.id
            assert first_alert.incident_id == incident_id
            assert second_alert.incident_id == incident_id
        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_post_event_outcomes_wait_for_elapsed_horizon_and_finalized_candles():
    async with SessionFactory() as session:
        try:
            await add_alert(session, minute=0)
            add_candle(
                session,
                BASE,
                open_price="100",
                high="101",
                low="99",
                close="100",
            )
            five_minute = add_candle(
                session,
                BASE + timedelta(minutes=5),
                open_price="100",
                high="106",
                low="100",
                close="105",
            )
            add_candle(
                session,
                BASE + timedelta(minutes=15),
                open_price="105",
                high="111",
                low="104",
                close="110",
            )
            add_candle(
                session,
                BASE + timedelta(hours=1),
                open_price="110",
                high="121",
                low="109",
                close="120",
            )
            await session.flush()

            incident = (
                await sync_market_incidents(
                    session,
                    SYMBOL,
                    as_of=BASE + timedelta(minutes=4),
                )
            )[0]
            assert incident.outcome_5m_return is None
            assert incident.outcome_15m_return is None
            assert incident.outcome_1h_return is None

            await refresh_market_incident_outcomes(
                session,
                SYMBOL,
                as_of=BASE + timedelta(minutes=6),
            )
            assert incident.outcome_5m_return == pytest.approx(0.05)
            assert incident.outcome_5m_price == Decimal("105")
            assert incident.outcome_5m_time == BASE + timedelta(minutes=5)
            assert incident.outcome_15m_return is None
            assert incident.outcome_1h_return is None

            await refresh_market_incident_outcomes(
                session,
                SYMBOL,
                as_of=BASE + timedelta(minutes=16),
            )
            assert incident.outcome_15m_return == pytest.approx(0.10)
            assert incident.outcome_15m_price == Decimal("110")
            assert incident.outcome_1h_return is None

            await refresh_market_incident_outcomes(
                session,
                SYMBOL,
                as_of=BASE + timedelta(minutes=61),
            )
            assert incident.outcome_1h_return == pytest.approx(0.20)
            assert incident.outcome_1h_price == Decimal("120")
        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_outcome_is_not_recorded_from_a_provisional_candle():
    async with SessionFactory() as session:
        try:
            await add_alert(session)
            add_candle(
                session,
                BASE,
                open_price="100",
                high="101",
                low="99",
                close="100",
            )
            provisional = add_candle(
                session,
                BASE + timedelta(minutes=5),
                open_price="100",
                high="106",
                low="100",
                close="105",
                finalized=False,
            )
            await session.flush()

            incident = (await sync_market_incidents(
                session,
                SYMBOL,
                as_of=BASE + timedelta(minutes=6),
            ))[0]
            assert incident.outcome_5m_return is None

            provisional.is_finalized = True
            await session.flush()
            await refresh_market_incident_outcomes(
                session,
                SYMBOL,
                as_of=BASE + timedelta(minutes=6),
            )
            assert incident.outcome_5m_return == pytest.approx(0.05)
        finally:
            await session.rollback()
