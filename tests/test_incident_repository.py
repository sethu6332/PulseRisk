from datetime import UTC, datetime
from decimal import Decimal

import pytest

from pulserisk.storage.database import SessionFactory
from pulserisk.storage.incident_repository import (
    get_market_incident,
    list_incident_alerts,
    list_market_incidents,
)
from pulserisk.storage.models import (
    MarketAlertRecord,
    MarketIncidentRecord,
    ModelScoreRecord,
)

BASE = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
SYMBOL = "INCIDENTREPOUSDT"


@pytest.mark.asyncio
async def test_incident_repository_reads_incidents_and_linked_alerts():
    async with SessionFactory() as session:
        try:
            score = ModelScoreRecord(
                exchange="binance",
                market_type="spot",
                symbol=SYMBOL,
                feature_time=BASE,
                model_name="online_iforest",
                model_version="1.0",
                feature_version="v1",
                score=0.4,
                samples_seen=300,
                feature_snapshot={"return_1h": 0.02},
                model_parameters={"trees": 100},
            )
            session.add(score)
            await session.flush()

            alert = MarketAlertRecord(
                model_score_id=score.id,
                symbol=SYMBOL,
                feature_time=BASE,
                calibrated_score=0.997,
                alert_threshold=0.99,
                severity="high",
                evidence={"features": {"return_1h": 0.02}},
            )
            session.add(alert)
            await session.flush()

            incident = MarketIncidentRecord(
                exchange="binance",
                market_type="spot",
                symbol=SYMBOL,
                start_time=BASE,
                end_time=BASE,
                peak_alert_id=alert.id,
                peak_calibrated_score=0.997,
                severity="high",
                alert_count=1,
                open=Decimal("100"),
                high=Decimal("102"),
                low=Decimal("99"),
                close=Decimal("101"),
                price_range=Decimal("3"),
                base_volume=Decimal("2"),
                quote_volume=Decimal("202"),
                buy_volume=Decimal("1.2"),
                sell_volume=Decimal("0.8"),
                trade_count=10,
                candle_count=1,
                peak_feature_snapshot={"return_1h": 0.02},
                detector_metadata={"model_name": "online_iforest"},
            )
            session.add(incident)
            await session.flush()
            alert.incident_id = incident.id
            await session.flush()

            fetched = await get_market_incident(
                session,
                symbol=SYMBOL.lower(),
                incident_id=incident.id,
            )
            listed = await list_market_incidents(session, symbol=SYMBOL)
            linked_alerts = await list_incident_alerts(
                session,
                incident_ids=[incident.id],
            )

            assert fetched is not None
            assert fetched.id == incident.id
            assert listed == [incident]
            assert [item.id for item in linked_alerts] == [alert.id]
        finally:
            await session.rollback()
