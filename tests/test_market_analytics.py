from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from pulserisk.analytics.market_analytics import (
    get_market_analytics_peaks,
    get_market_analytics_summary,
    get_market_incident_outcome_analytics,
)
from pulserisk.storage.database import SessionFactory
from pulserisk.storage.models import (
    Candle,
    MarketAlertRecord,
    MarketFeatureRecord,
    MarketIncidentRecord,
    ModelScoreRecord,
)

SYMBOL = "MARKETANALYTICSUSDT"
BASE = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def add_candle(
    session,
    minute,
    *,
    open_price,
    high,
    low,
    close,
    volume,
    quote_volume,
    trade_count,
    interval="1m",
    finalized=True,
):
    open_time = BASE + timedelta(minutes=minute)
    session.add(
        Candle(
            exchange="binance",
            market_type="spot",
            symbol=SYMBOL,
            interval=interval,
            open_time=open_time,
            close_time=open_time + timedelta(minutes=1) - timedelta(milliseconds=1),
            open=Decimal(str(open_price)),
            high=Decimal(str(high)),
            low=Decimal(str(low)),
            close=Decimal(str(close)),
            volume=Decimal(str(volume)),
            quote_volume=Decimal(str(quote_volume)),
            buy_volume=Decimal(str(volume)) / 2,
            sell_volume=Decimal(str(volume)) / 2,
            trade_count=trade_count,
            is_finalized=finalized,
        )
    )


async def add_score_and_alert(session, minute, *, score, calibrated):
    feature_time = BASE + timedelta(minutes=minute + 1)
    score_row = ModelScoreRecord(
        exchange="binance",
        market_type="spot",
        symbol=SYMBOL,
        feature_time=feature_time,
        model_name="online_iforest",
        model_version="1.0",
        feature_version="v1",
        score=score,
        samples_seen=400 + minute,
        feature_snapshot={"minute": minute},
        model_parameters={"trees": 100},
    )
    session.add(score_row)
    await session.flush()
    alert_row = MarketAlertRecord(
        model_score_id=score_row.id,
        symbol=SYMBOL,
        feature_time=feature_time,
        calibrated_score=calibrated,
        alert_threshold=0.99,
        severity="high",
        status="open",
        evidence={"features": {"minute": minute}},
    )
    session.add(alert_row)
    await session.flush()
    return score_row, alert_row


def add_feature(
    session,
    minute,
    *,
    volatility5,
    volatility15,
    volatility1h,
    volume,
    trade_ratio,
):
    feature_time = BASE + timedelta(minutes=minute + 1)
    session.add(
        MarketFeatureRecord(
            exchange="binance",
            market_type="spot",
            symbol=SYMBOL,
            feature_time=feature_time,
            feature_version="v1",
            log_return_1m=0.01,
            volatility_5m=volatility5,
            volatility_15m=volatility15,
            volatility_1h=volatility1h,
            return_1h=0.02,
            relative_volume_1m=volume,
            volume_imbalance_1m=0.1,
            trade_count_ratio=trade_ratio,
        )
    )


def add_incident(
    session,
    minute,
    *,
    duration_minutes,
    severity,
    peak_score,
    relative_volume,
    outcome_5m=None,
    outcome_5m_time=None,
    outcome_15m=None,
    outcome_15m_time=None,
    outcome_1h=None,
    outcome_1h_time=None,
):
    start_time = BASE + timedelta(minutes=minute)
    session.add(
        MarketIncidentRecord(
            exchange="binance",
            market_type="spot",
            symbol=SYMBOL,
            start_time=start_time,
            end_time=start_time + timedelta(minutes=duration_minutes),
            peak_alert_id=minute + 1000,
            peak_calibrated_score=peak_score,
            severity=severity,
            alert_count=1,
            base_volume=Decimal("10"),
            quote_volume=Decimal("1000"),
            buy_volume=Decimal("5"),
            sell_volume=Decimal("5"),
            trade_count=100,
            candle_count=1,
            peak_feature_snapshot={"relative_volume_1m": relative_volume},
            detector_metadata={"model_name": "online_iforest"},
            outcome_5m_return=outcome_5m,
            outcome_5m_price=Decimal("101") if outcome_5m is not None else None,
            outcome_5m_time=outcome_5m_time,
            outcome_15m_return=outcome_15m,
            outcome_15m_price=Decimal("102") if outcome_15m is not None else None,
            outcome_15m_time=outcome_15m_time,
            outcome_1h_return=outcome_1h,
            outcome_1h_price=Decimal("103") if outcome_1h is not None else None,
            outcome_1h_time=outcome_1h_time,
        )
    )


@pytest.mark.asyncio
async def test_summary_returns_exact_price_action_and_database_counts():
    async with SessionFactory() as session:
        try:
            add_candle(
                session,
                0,
                open_price=100,
                high=110,
                low=99,
                close=108,
                volume=2,
                quote_volume=200,
                trade_count=10,
            )
            add_candle(
                session,
                1,
                open_price=108,
                high=112,
                low=105,
                close=106,
                volume=3,
                quote_volume=320,
                trade_count=20,
            )
            add_candle(
                session,
                2,
                open_price=106,
                high=108,
                low=95,
                close=96,
                volume=4,
                quote_volume=384,
                trade_count=30,
            )
            add_candle(
                session,
                1,
                open_price=100,
                high=150,
                low=50,
                close=150,
                volume=100,
                quote_volume=10000,
                trade_count=1000,
                interval="5m",
            )
            add_candle(
                session,
                2.5,
                open_price=100,
                high=200,
                low=1,
                close=199,
                volume=1000,
                quote_volume=100000,
                trade_count=10000,
                finalized=False,
            )
            add_candle(
                session,
                10,
                open_price=96,
                high=99,
                low=94,
                close=98,
                volume=9,
                quote_volume=900,
                trade_count=90,
            )
            add_feature(
                session,
                0,
                volatility5=0.1,
                volatility15=0.2,
                volatility1h=0.3,
                volume=1.5,
                trade_ratio=2,
            )
            add_feature(
                session,
                1,
                volatility5=0.4,
                volatility15=0.25,
                volatility1h=0.35,
                volume=2.5,
                trade_ratio=5,
            )
            await add_score_and_alert(
                session,
                0,
                score=0.4,
                calibrated=0.95,
            )
            await add_score_and_alert(
                session,
                1,
                score=0.8,
                calibrated=0.98,
            )
            add_incident(
                session,
                0,
                duration_minutes=2,
                severity="high",
                peak_score=0.98,
                relative_volume=3.2,
            )
            add_incident(
                session,
                1,
                duration_minutes=1,
                severity="critical",
                peak_score=0.995,
                relative_volume=5.1,
            )
            await session.flush()

            result = await get_market_analytics_summary(
                session,
                SYMBOL,
                BASE,
                BASE + timedelta(minutes=3),
            )

            assert result.sample_counts.candles == 3
            assert result.sample_counts.features == 2
            assert result.sample_counts.model_scores == 2
            assert result.sample_counts.alerts == 2
            assert result.sample_counts.incidents == 2
            assert result.price_action_sample_count == 3
            assert result.open == 100
            assert result.close == 96
            assert result.high == 112
            assert result.low == 95
            assert result.price_range == 17
            assert result.return_pct == pytest.approx(-4)
            assert result.range_pct == pytest.approx(17)
            assert result.max_drawdown_pct == pytest.approx(100 * 16 / 112)
            assert result.max_swing_pct == pytest.approx(100 * 13 / 106)
            assert result.base_volume == 9
            assert result.quote_volume == 904
            assert result.trade_count == 60
            assert len(result.source_candle_ids) == 3
            assert result.source_candle_ids_truncated is False
            assert result.max_drawdown_time == BASE + timedelta(minutes=2)
        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_peaks_and_incident_rankings_have_exact_timestamps_and_ids():
    async with SessionFactory() as session:
        try:
            add_feature(
                session,
                0,
                volatility5=0.1,
                volatility15=0.5,
                volatility1h=0.3,
                volume=1.5,
                trade_ratio=2,
            )
            add_feature(
                session,
                1,
                volatility5=0.4,
                volatility15=0.25,
                volatility1h=0.7,
                volume=2.5,
                trade_ratio=5,
            )
            score1, alert1 = await add_score_and_alert(
                session,
                0,
                score=0.4,
                calibrated=0.95,
            )
            score2, alert2 = await add_score_and_alert(
                session,
                1,
                score=0.8,
                calibrated=0.98,
            )
            add_incident(
                session,
                0,
                duration_minutes=2,
                severity="high",
                peak_score=0.98,
                relative_volume=3.2,
            )
            add_incident(
                session,
                1,
                duration_minutes=1,
                severity="critical",
                peak_score=0.995,
                relative_volume=5.1,
            )
            await session.flush()

            result = await get_market_analytics_peaks(
                session,
                SYMBOL,
                BASE,
                BASE + timedelta(minutes=3),
                limit=5,
            )

            by_metric = {item.metric: item for item in result.feature_peaks}
            assert by_metric["volatility_5m"].value == pytest.approx(0.4)
            assert by_metric["volatility_5m"].timestamp == BASE + timedelta(minutes=2)
            assert by_metric["volatility_15m"].value == pytest.approx(0.5)
            assert by_metric["volatility_1h"].source_record_id is not None
            assert by_metric["relative_volume_1m"].value == pytest.approx(2.5)
            assert by_metric["trade_count_ratio"].value == pytest.approx(5)
            assert result.raw_score_peak.source_record_id == score2.id
            assert result.raw_score_peak.value == pytest.approx(0.8)
            assert result.calibrated_alert_peak.source_record_id == alert2.id
            assert result.calibrated_alert_peak.value == pytest.approx(0.98)
            volume_rank = result.incident_rankings["volume_expansion"]
            assert volume_rank[0].severity == "critical"
            assert volume_rank[0].value == pytest.approx(5.1)
            score_rank = result.incident_rankings["peak_calibrated_score"]
            assert score_rank[0].value == pytest.approx(0.995)
            duration_rank = result.incident_rankings["duration_seconds"]
            assert duration_rank[0].value == pytest.approx(120)
            assert result.incident_sample_count == 2
            assert result.ranking_limit == 5
            assert score1.id != score2.id
            assert alert1.id != alert2.id
        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_outcome_aggregates_filter_severity_and_unelapsed_horizons():
    async with SessionFactory() as session:
        try:
            as_of = BASE + timedelta(hours=2)
            add_incident(
                session,
                0,
                duration_minutes=1,
                severity="high",
                peak_score=0.99,
                relative_volume=2,
                outcome_5m=0.10,
                outcome_5m_time=BASE + timedelta(minutes=6),
                outcome_15m=0.20,
                outcome_15m_time=BASE + timedelta(minutes=16),
                outcome_1h=0.30,
                outcome_1h_time=BASE + timedelta(hours=1, minutes=1),
            )
            add_incident(
                session,
                10,
                duration_minutes=1,
                severity="high",
                peak_score=0.995,
                relative_volume=3,
                outcome_5m=-0.02,
                outcome_5m_time=BASE + timedelta(minutes=16),
                outcome_15m=0.04,
                outcome_15m_time=BASE + timedelta(minutes=26),
                outcome_1h=0.10,
                outcome_1h_time=BASE + timedelta(hours=1, minutes=11),
            )
            add_incident(
                session,
                118,
                duration_minutes=1,
                severity="high",
                peak_score=0.999,
                relative_volume=4,
                outcome_5m=0.99,
                outcome_5m_time=as_of + timedelta(minutes=1),
                outcome_15m=0.99,
                outcome_15m_time=as_of + timedelta(minutes=2),
                outcome_1h=0.99,
                outcome_1h_time=as_of + timedelta(minutes=3),
            )
            add_incident(
                session,
                20,
                duration_minutes=1,
                severity="medium",
                peak_score=0.97,
                relative_volume=1.5,
                outcome_5m=0.05,
                outcome_5m_time=BASE + timedelta(minutes=26),
            )
            await session.flush()

            result = await get_market_incident_outcome_analytics(
                session,
                SYMBOL,
                BASE,
                BASE + timedelta(hours=3),
                severity="high",
                as_of=as_of,
                limit=10,
            )

            five = next(item for item in result.groups if item.horizon == "5m")
            fifteen = next(item for item in result.groups if item.horizon == "15m")
            one_hour = next(item for item in result.groups if item.horizon == "1h")
            assert five.sample_count == 2
            assert five.average_return == pytest.approx(0.04)
            assert five.median_return == pytest.approx(0.04)
            assert five.minimum_return == pytest.approx(-0.02)
            assert five.maximum_return == pytest.approx(0.10)
            assert len(five.source_incident_ids) == 2
            assert fifteen.sample_count == 2
            assert fifteen.average_return == pytest.approx(0.12)
            assert fifteen.median_return == pytest.approx(0.12)
            assert one_hour.sample_count == 2
            assert one_hour.average_return == pytest.approx(0.20)
            assert all(item.severity == "high" for item in result.groups)
        finally:
            await session.rollback()


@pytest.mark.asyncio
async def test_empty_analytics_data_returns_null_peaks_and_zero_samples():
    async with SessionFactory() as session:
        result = await get_market_analytics_summary(
            session,
            SYMBOL,
            BASE,
            BASE + timedelta(hours=1),
        )
        peaks = await get_market_analytics_peaks(
            session,
            SYMBOL,
            BASE,
            BASE + timedelta(hours=1),
        )
        outcomes = await get_market_incident_outcome_analytics(
            session,
            SYMBOL,
            BASE,
            BASE + timedelta(hours=1),
            as_of=BASE + timedelta(hours=2),
        )

        assert result.sample_counts.candles == 0
        assert result.price_action_sample_count == 0
        assert result.open is None
        assert result.return_pct is None
        assert all(item.value is None for item in peaks.feature_peaks)
        assert peaks.raw_score_peak.value is None
        assert peaks.calibrated_alert_peak.value is None
        assert all(item.sample_count == 0 for item in outcomes.groups)


def test_analytics_window_requires_aware_ordered_timestamps():
    from pulserisk.analytics.market_analytics import validate_analytics_window

    with pytest.raises(ValueError, match="timezone"):
        validate_analytics_window(
            datetime(2026, 12, 1),
            BASE + timedelta(hours=1),
        )
    with pytest.raises(ValueError, match="earlier"):
        validate_analytics_window(
            BASE + timedelta(hours=1),
            BASE,
        )


async def test_agent_report_uses_persisted_candles_scores_alerts_and_incidents():
    from pulserisk.assistant.market_tools import execute_market_tool
    from pulserisk.assistant.report import market_report
    from pulserisk.assistant.schemas import AssistantIntent

    async with SessionFactory() as session:
        for minute in range(3):
            add_candle(
                session,
                minute,
                open_price=100,
                high=104,
                low=99,
                close=100 + minute,
                volume=2,
                quote_volume=200,
                trade_count=1,
            )
        _, alert = await add_score_and_alert(session, 0, score=0.6, calibrated=0.999)
        add_incident(
            session,
            0,
            duration_minutes=2,
            severity="critical",
            peak_score=0.999,
            relative_volume=2,
        )
        await session.flush()

        async def read(tool, **options):
            step = AssistantIntent(
                route="market",
                market_tool=tool,
                symbol=SYMBOL,
                start_time=BASE,
                end_time=BASE + timedelta(minutes=3),
                **options,
            )
            output = await execute_market_tool(session, step)
            report, _ = market_report(step, output)
            assert f"[[market:query:{tool}]]" in report
            return output["result"]

        report = await read("get_market_analytics")
        assert report["summary"]["return_pct"] == pytest.approx(2)
        assert report["statistics"]["raw_scores"]["mean"] == pytest.approx(0.6)
        assert report["statistics"]["alerts_by_severity"]["high"]["count"] == 1
        assert report["statistics"]["realized_volatility_pct"] > 0
        assert (await read("get_alerts", alert_ids=[alert.id]))["alerts"][0][
            "id"
        ] == alert.id
        detail = await read("get_alerts", alert_ids=[alert.id])
        assert detail["alerts"][0]["finalized_1m"]["base_volume"] == 2
        assert detail["alerts"][0]["raw_score"] == 0.6
        assert not (await read("get_alerts", severities=["critical"]))["alerts"]
        assert len((await read("get_candles"))["rows"]) == 3
        assert (await read("get_scores"))["rows"][0]["score"] == 0.6
        assert (await read("get_incidents"))["incidents"][0][
            "alert_span_seconds"
        ] == 120
        await session.rollback()
