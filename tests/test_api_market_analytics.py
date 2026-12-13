from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from pulserisk.analytics.schemas import (
    AnalyticsPeak,
    AnalyticsSampleCounts,
    MarketAnalyticsPeaks,
    MarketAnalyticsSummary,
    MarketIncidentOutcomeAnalytics,
)
from pulserisk.api.main import (
    app,
    get_session,
    market_analytics_peaks,
    market_analytics_summary,
    market_incident_outcome_analytics,
)

BASE = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
END = BASE + timedelta(hours=1)


@pytest.mark.asyncio
async def test_summary_endpoint_passes_explicit_window_to_analytics_service(
    monkeypatch,
):
    expected = MarketAnalyticsSummary(
        symbol="BTCUSDT",
        start_time=BASE,
        end_time=END,
        sample_counts=AnalyticsSampleCounts(
            candles=10,
            features=5,
            model_scores=5,
            alerts=2,
            incidents=1,
        ),
        price_action_sample_count=10,
        first_candle_id=1,
        first_candle_time=BASE,
        open=100,
        last_candle_id=10,
        last_candle_time=END - timedelta(minutes=1),
        close=105,
        high=110,
        high_candle_id=8,
        high_time=END - timedelta(minutes=3),
        low=95,
        low_candle_id=4,
        low_time=BASE + timedelta(minutes=3),
        price_range=15,
        return_pct=5,
        range_pct=15,
        max_drawdown_pct=2,
        max_drawdown_candle_id=9,
        max_drawdown_time=END - timedelta(minutes=2),
        max_swing_pct=3,
        max_swing_candle_id=8,
        max_swing_time=END - timedelta(minutes=3),
        base_volume=20,
        quote_volume=2050,
        trade_count=100,
        source_candle_ids=[1, 2, 3],
        source_candle_ids_truncated=False,
    )
    service = AsyncMock(return_value=expected)
    monkeypatch.setattr(
        "pulserisk.api.main.get_market_analytics_summary",
        service,
    )

    session = object()
    result = await market_analytics_summary(
        "btcusdt",
        session,
        BASE,
        END,
    )

    assert result == expected
    assert service.await_args.args == (session, "btcusdt", BASE, END)


@pytest.mark.asyncio
async def test_peaks_endpoint_passes_limit_and_time_window(monkeypatch):
    expected = MarketAnalyticsPeaks(
        symbol="BTCUSDT",
        start_time=BASE,
        end_time=END,
        incident_sample_count=4,
        ranking_limit=10,
        feature_peaks=[
            AnalyticsPeak(
                metric="volatility_5m",
                source_table="market_features",
                source_record_id=9,
                timestamp=BASE + timedelta(minutes=9),
                value=0.5,
                sample_count=10,
            )
        ],
        raw_score_peak=AnalyticsPeak(
            metric="raw_anomaly_score",
            source_table="model_scores",
            source_record_id=21,
            timestamp=BASE,
            value=0.8,
            sample_count=10,
        ),
        calibrated_alert_peak=AnalyticsPeak(
            metric="calibrated_alert_score",
            source_table="market_alerts",
            source_record_id=31,
            timestamp=BASE,
            value=0.99,
            sample_count=2,
        ),
        incident_rankings={
            "volume_expansion": [],
            "peak_calibrated_score": [],
            "duration_seconds": [],
        },
    )
    service = AsyncMock(return_value=expected)
    monkeypatch.setattr(
        "pulserisk.api.main.get_market_analytics_peaks",
        service,
    )

    result = await market_analytics_peaks(
        "BTCUSDT",
        object(),
        BASE,
        END,
        limit=7,
    )

    assert result == expected
    assert service.await_args.kwargs["limit"] == 7
    assert service.await_args.args[1:] == ("BTCUSDT", BASE, END)


@pytest.mark.asyncio
async def test_outcomes_endpoint_passes_severity_and_record_id_limit(monkeypatch):
    expected = MarketIncidentOutcomeAnalytics(
        symbol="BTCUSDT",
        start_time=BASE,
        end_time=END,
        as_of=END,
        severity_filter="critical",
        groups=[],
    )
    service = AsyncMock(return_value=expected)
    monkeypatch.setattr(
        "pulserisk.api.main.get_market_incident_outcome_analytics",
        service,
    )

    result = await market_incident_outcome_analytics(
        "BTCUSDT",
        object(),
        BASE,
        END,
        severity="critical",
        limit=25,
    )

    assert result == expected
    assert service.await_args.kwargs == {
        "severity": "critical",
        "limit": 25,
    }


@pytest.mark.asyncio
async def test_analytics_endpoints_reject_invalid_time_windows(monkeypatch):
    service = AsyncMock()
    monkeypatch.setattr(
        "pulserisk.api.main.get_market_analytics_summary",
        service,
    )

    with pytest.raises(HTTPException) as error:
        await market_analytics_summary(
            "BTCUSDT",
            object(),
            END,
            BASE,
        )

    assert error.value.status_code == 422
    assert "earlier" in error.value.detail
    service.assert_not_awaited()



@pytest.mark.asyncio
async def test_fastapi_validates_analytics_limit_and_severity_query_parameters():
    async def override_session():
        yield object()

    previous_override = app.dependency_overrides.get(get_session)
    app.dependency_overrides[get_session] = override_session
    params = {
        "start_time": BASE.isoformat(),
        "end_time": END.isoformat(),
    }
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            invalid_limit = await client.get(
                "/api/markets/BTCUSDT/analytics/peaks",
                params={**params, "limit": 0},
            )
            invalid_severity = await client.get(
                "/api/markets/BTCUSDT/analytics/incident-outcomes",
                params={**params, "severity": "urgent"},
            )
            naive_start = await client.get(
                "/api/markets/BTCUSDT/analytics/summary",
                params={
                    "start_time": "2026-12-01T10:00:00",
                    "end_time": END.isoformat(),
                },
            )
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_session, None)
        else:
            app.dependency_overrides[get_session] = previous_override

    assert invalid_limit.status_code == 422
    assert invalid_severity.status_code == 422
    assert naive_start.status_code == 422
