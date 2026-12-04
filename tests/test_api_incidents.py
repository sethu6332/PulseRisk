from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from pulserisk.api.main import market_incidents

BASE = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def make_row(alert_id, minute, score, severity):
    return SimpleNamespace(
        id=alert_id,
        symbol="BTCUSDT",
        feature_time=BASE + timedelta(minutes=minute),
        calibrated_score=score,
        severity=severity,
    )


class FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class FakeSession:
    def __init__(self, rows):
        self.rows = rows

    async def scalars(self, statement):
        self.statement = statement
        return FakeResult(self.rows)


@pytest.mark.asyncio
async def test_incident_endpoint_groups_persisted_alerts():
    session = FakeSession([
        make_row(3, 10, 0.999, "critical"),
        make_row(2, 3, 0.996, "high"),
        make_row(1, 0, 0.991, "medium"),
    ])

    result = await market_incidents("btcusdt", session)

    assert result["symbol"] == "BTCUSDT"
    assert result["alert_count"] == 3
    assert result["incident_count"] == 2

    first = result["incidents"][0]
    assert first["alert_ids"] == [1, 2]
    assert first["alert_count"] == 2
    assert first["severity"] == "high"

    second = result["incidents"][1]
    assert second["alert_ids"] == [3]
    assert second["severity"] == "critical"


@pytest.mark.asyncio
async def test_incident_endpoint_returns_empty_list_without_alerts():
    session = FakeSession([])

    result = await market_incidents("BTCUSDT", session)

    assert result["alert_count"] == 0
    assert result["incident_count"] == 0
    assert result["incidents"] == []
