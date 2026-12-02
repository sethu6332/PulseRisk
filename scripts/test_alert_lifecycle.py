import asyncio

from sqlalchemy import select

from pulserisk.storage.alert_repository import (
    acknowledge_alert,
    create_alert,
    get_alert,
    resolve_alert,
)
from pulserisk.storage.database import SessionFactory, close_database
from pulserisk.storage.models import MarketAlertRecord, ModelScoreRecord


class RollbackProbe(Exception):
    pass


async def main():
    alert_id = None

    try:
        try:
            async with SessionFactory() as session:
                async with session.begin():
                    score = await session.scalar(
                        select(ModelScoreRecord)
                        .outerjoin(
                            MarketAlertRecord,
                            ModelScoreRecord.id
                            == MarketAlertRecord.model_score_id,
                        )
                        .where(
                            ModelScoreRecord.symbol == "BTCUSDT",
                            MarketScoreFilter.not_alerted(),
                        )
                        .order_by(
                            ModelScoreRecord.feature_time.desc()
                        )
                        .limit(1)
                    )

                    if score is None:
                        raise RuntimeError(
                            "No unused BTCUSDT model score available."
                        )

                    alert_id = await create_alert(
                        session,
                        model_score_id=score.id,
                        symbol=score.symbol,
                        feature_time=score.feature_time,
                        calibrated_score=0.995,
                        alert_threshold=0.990,
                        severity="high",
                        evidence={"test": True},
                    )

                    if alert_id is None:
                        raise RuntimeError("Temporary alert was not created.")

                    print("Alert created:", alert_id)

                    acknowledged = await acknowledge_alert(
                        session, alert_id
                    )
                    alert = await get_alert(session, alert_id)

                    print("Acknowledged:", acknowledged)
                    print("Status after acknowledgement:", alert.status)

                    resolved = await resolve_alert(session, alert_id)
                    alert = await get_alert(session, alert_id)

                    print("Resolved:", resolved)
                    print("Status after resolution:", alert.status)

                    raise RollbackProbe()

        except RollbackProbe:
            print("Test transaction rolled back.")

        async with SessionFactory() as session:
            remaining = await get_alert(session, alert_id)
            print("Test alert remains in database:", remaining is not None)

    finally:
        await close_database()


class MarketScoreFilter:
    @staticmethod
    def not_alerted():
        return MarketAlertRecord.id.is_(None)


if __name__ == "__main__":
    asyncio.run(main())
