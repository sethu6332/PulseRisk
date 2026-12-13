from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from pulserisk.api.main import market_incident_detail, market_incidents

BASE = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


class FakeSession:
    @asynccontextmanager
    async def begin(self):
        yield


def make_incident(incident_id=17):
    return SimpleNamespace(
        id=incident_id,
        symbol="BTCUSDT",
        start_time=BASE,
        end_time=BASE + timedelta(minutes=4),
        peak_alert_id=22,
        peak_calibrated_score=0.999,
        severity="critical",
        alert_count=2,
        open=Decimal("100"),
        high=Decimal("112"),
        low=Decimal("97"),
        close=Decimal("109"),
        price_range=Decimal("15"),
        base_volume=Decimal("5"),
        quote_volume=Decimal("500"),
        buy_volume=Decimal("3"),
        sell_volume=Decimal("2"),
        trade_count=30,
        candle_count=2,
        peak_feature_snapshot={"return_1h": 0.03},
        detector_metadata={"model_name": "online_iforest"},
        outcome_5m_return=0.05,
        outcome_5m_price=Decimal("114.45"),
        outcome_5m_time=BASE + timedelta(minutes=9),
        outcome_15m_return=None,
        outcome_15m_price=None,
        outcome_15m_time=None,
        outcome_1h_return=None,
        outcome_1h_price=None,
        outcome_1h_time=None,
    )


def make_alert(alert_id, incident_id=17):
    return SimpleNamespace(
        id=alert_id,
        incident_id=incident_id,
        model_score_id=100 + alert_id,
        symbol="BTCUSDT",
        feature_time=BASE + timedelta(minutes=alert_id),
        created_at=BASE + timedelta(minutes=alert_id),
        calibrated_score=0.995 + alert_id / 10000,
        alert_threshold=0.99,
        severity="critical",
        status="open",
        acknowledged_at=None,
        resolved_at=None,
        evidence={"features": {"return_1h": 0.02}},
    )


@pytest.mark.asyncio
async def test_incident_list_returns_persisted_incidents_and_linked_alert_ids(
    monkeypatch,
):
    incident = make_incident()
    alerts = [make_alert(21), make_alert(22)]
    sync = AsyncMock(return_value=[incident])
    list_incidents = AsyncMock(return_value=[incident])
    list_alerts = AsyncMock(return_value=alerts)
    monkeypatch.setattr("pulserisk.api.main.sync_market_incidents", sync)
    monkeypatch.setattr("pulserisk.api.main.list_market_incidents", list_incidents)
    monkeypatch.setattr("pulserisk.api.main.list_incident_alerts", list_alerts)

    result = await market_incidents("btcusdt", FakeSession(), limit=10)

    assert result["symbol"] == "BTCUSDT"
    assert result["alert_count"] == 2
    assert result["incident_count"] == 1
    assert result["incidents"][0]["id"] == incident.id
    assert result["incidents"][0]["alert_ids"] == [21, 22]
    assert result["incidents"][0]["market_context"]["high"] == 112.0
    assert result["incidents"][0]["outcomes"]["5m"]["return"] == 0.05
    sync.assert_awaited_once()


@pytest.mark.asyncio
async def test_incident_detail_returns_full_context_and_linked_alerts(monkeypatch):
    incident = make_incident()
    alerts = [make_alert(21), make_alert(22)]
    monkeypatch.setattr(
        "pulserisk.api.main.sync_market_incidents",
        AsyncMock(return_value=[incident]),
    )
    refresh = AsyncMock(return_value=1)
    monkeypatch.setattr(
        "pulserisk.api.main.refresh_market_incident_outcomes",
        refresh,
    )
    monkeypatch.setattr(
        "pulserisk.api.main.get_market_incident",
        AsyncMock(return_value=incident),
    )
    monkeypatch.setattr(
        "pulserisk.api.main.list_incident_alerts",
        AsyncMock(return_value=alerts),
    )

    result = await market_incident_detail("BTCUSDT", incident.id, FakeSession())

    assert result["id"] == incident.id
    assert result["peak_feature_snapshot"] == {"return_1h": 0.03}
    assert result["detector_metadata"]["model_name"] == "online_iforest"
    assert len(result["alerts"]) == 2
    assert result["alerts"][0]["incident_id"] == incident.id
    refresh.assert_awaited_once()


@pytest.mark.asyncio
async def test_incident_detail_returns_404_for_unknown_incident(monkeypatch):
    monkeypatch.setattr(
        "pulserisk.api.main.sync_market_incidents",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(
        "pulserisk.api.main.refresh_market_incident_outcomes",
        AsyncMock(return_value=0),
    )
    monkeypatch.setattr(
        "pulserisk.api.main.get_market_incident",
        AsyncMock(return_value=None),
    )

    with pytest.raises(HTTPException) as error:
        await market_incident_detail("BTCUSDT", 999, FakeSession())

    assert error.value.status_code == 404
    assert error.value.detail == "Incident not found."
