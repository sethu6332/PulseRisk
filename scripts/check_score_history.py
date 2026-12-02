import asyncio
from statistics import mean, median

from sqlalchemy import func, select

from pulserisk.storage.database import SessionFactory, close_database
from pulserisk.storage.models import ModelScoreRecord


async def main():
    try:
        async with SessionFactory() as session:
            total = await session.scalar(
                select(func.count())
                .select_from(ModelScoreRecord)
                .where(
                    ModelScoreRecord.symbol == "BTCUSDT",
                    ModelScoreRecord.model_name == "online_iforest",
                    ModelScoreRecord.model_version == "1.0",
                )
            )

            statement = (
                select(ModelScoreRecord.score)
                .where(
                    ModelScoreRecord.symbol == "BTCUSDT",
                    ModelScoreRecord.model_name == "online_iforest",
                    ModelScoreRecord.model_version == "1.0",
                )
                .order_by(ModelScoreRecord.feature_time.desc())
                .limit(1000)
            )

            scores = list((await session.scalars(statement)).all())
            scores.reverse()

            print("\nHISTORICAL SCORE BASELINE")
            print(f"Total saved scores: {total}")
            print(f"Recent scores inspected: {len(scores)}")

            if scores:
                print(f"Minimum: {min(scores):.4f}")
                print(f"Maximum: {max(scores):.4f}")
                print(f"Mean:    {mean(scores):.4f}")
                print(f"Median:  {median(scores):.4f}")
    finally:
        await close_database()


if __name__ == "__main__":
    asyncio.run(main())
