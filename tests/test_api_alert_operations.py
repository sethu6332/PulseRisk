from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from pulserisk.api.main import (
    acknowledge_market_alert,
    market_alerts,
    resolve_market_alert,
)

ALERT_TIME = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


class FakeSession:
    @asynccontextmanager
    async def begin(self):
        yield

    async def refresh(self, instance):
        return None


class FakeScalarResult:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class FakeAlertListSession:
    def __init__(self, rows):
        self.rows = rows

    async def scalars(self, statement):
        return FakeScalarResult(self.rows)


def make_alert(status="open", symbol="BTCUSDT"):
    return SimpleNamespace(
        id=17,
        symbol=symbol,
        feature_time=ALERT_TIME,
        created_at=ALERT_TIME,
        calibrated_score=0.997,
        severity="high",
        status=status,
        acknowledged_at=None,
        resolved_at=None,
        evidence={"raw_score": 0.42},
    )


def patch_alert_repository(monkeypatch, alert):
    async def fake_get_alert(session, alert_id):
        if alert is not None and alert.id == alert_id:
            return alert
        return None

    async def fake_acknowledge_alert(session, alert_id):
        if alert.status != "open":
            return False
        alert.status = "acknowledged"
        alert.acknowledged_at = datetime.now(UTC)
        return True

    async def fake_resolve_alert(session, alert_id):
        if alert.status not in {"open", "acknowledged"}:
            return False
        alert.status = "resolved"
        alert.resolved_at = datetime.now(UTC)
        return True

    monkeypatch.setattr("pulserisk.api.main.get_alert", fake_get_alert)
    monkeypatch.setattr(
        "pulserisk.api.main.acknowledge_alert",
        fake_acknowledge_alert,
    )
    monkeypatch.setattr(
        "pulserisk.api.main.resolve_alert",
        fake_resolve_alert,
    )


@pytest.mark.asyncio
async def test_acknowledge_open_alert_returns_updated_status_and_timestamp(
    monkeypatch,
):
    alert = make_alert()
    patch_alert_repository(monkeypatch, alert)

    result = await acknowledge_market_alert("btcusdt", alert.id, FakeSession())

    assert result["status"] == "acknowledged"
    assert result["acknowledged_at"] is not None
    assert result["resolved_at"] is None
    assert result["symbol"] == "BTCUSDT"


@pytest.mark.asyncio
@pytest.mark.parametrize("initial_status", ["open", "acknowledged"])
async def test_resolve_open_or_acknowledged_alert_sets_resolved_timestamp(
    monkeypatch,
    initial_status,
):
    acknowledged_at = ALERT_TIME if initial_status == "acknowledged" else None
    alert = make_alert(status=initial_status)
    alert.acknowledged_at = acknowledged_at
    patch_alert_repository(monkeypatch, alert)

    result = await resolve_market_alert("BTCUSDT", alert.id, FakeSession())

    assert result["status"] == "resolved"
    assert result["acknowledged_at"] == acknowledged_at
    assert result["resolved_at"] is not None


@pytest.mark.asyncio
async def test_alert_list_includes_lifecycle_timestamps():
    alert = make_alert(status="resolved")
    alert.acknowledged_at = ALERT_TIME
    alert.resolved_at = ALERT_TIME

    result = await market_alerts(
        "BTCUSDT",
        FakeAlertListSession([alert]),
    )

    assert result["alerts"][0]["acknowledged_at"] == ALERT_TIME
    assert result["alerts"][0]["resolved_at"] == ALERT_TIME


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["acknowledge", "resolve"])
async def test_alert_transition_returns_404_for_missing_alert(monkeypatch, action):
    patch_alert_repository(monkeypatch, None)
    transition = (
        acknowledge_market_alert if action == "acknowledge" else resolve_market_alert
    )

    with pytest.raises(HTTPException) as error:
        await transition("BTCUSDT", 17, FakeSession())

    assert error.value.status_code == 404
    assert error.value.detail == "Alert not found."


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["acknowledge", "resolve"])
async def test_alert_transition_returns_404_for_alert_with_different_symbol(
    monkeypatch,
    action,
):
    alert = make_alert(symbol="ETHUSDT")
    patch_alert_repository(monkeypatch, alert)
    transition = (
        acknowledge_market_alert if action == "acknowledge" else resolve_market_alert
    )

    with pytest.raises(HTTPException) as error:
        await transition("BTCUSDT", alert.id, FakeSession())

    assert error.value.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["acknowledged", "resolved"])
async def test_acknowledging_non_open_alert_returns_409(monkeypatch, status):
    alert = make_alert(status=status)
    patch_alert_repository(monkeypatch, alert)

    with pytest.raises(HTTPException) as error:
        await acknowledge_market_alert("BTCUSDT", alert.id, FakeSession())

    assert error.value.status_code == 409
    assert "only be acknowledged" in error.value.detail


@pytest.mark.asyncio
async def test_resolving_already_resolved_alert_returns_409(monkeypatch):
    alert = make_alert(status="resolved")
    patch_alert_repository(monkeypatch, alert)

    with pytest.raises(HTTPException) as error:
        await resolve_market_alert("BTCUSDT", alert.id, FakeSession())

    assert error.value.status_code == 409
    assert "only be resolved" in error.value.detail
