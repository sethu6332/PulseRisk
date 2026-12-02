from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pulserisk.features.market_features import (
    MarketFeatures,
    compute_market_features,
)
from pulserisk.market.candles import CandleSnapshot
from pulserisk.storage.database import SessionFactory
from pulserisk.storage.feature_repository import upsert_feature
from pulserisk.storage.models import Candle


class MarketFeatureProcessor:
    """Calculate and persist features from finalized market candles."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] = SessionFactory,
    ) -> None:
        self.session_factory = session_factory

    async def process_latest(
        self,
        symbol: str,
    ) -> MarketFeatures | None:
        """Process the latest 61 finalized 1m candles."""

        async with self.session_factory() as session:
            async with session.begin():
                statement = (
                    select(Candle)
                    .where(
                        Candle.exchange == "binance",
                        Candle.market_type == "spot",
                        Candle.symbol == symbol.upper(),
                        Candle.interval == "1m",
                        Candle.is_finalized.is_(True),
                    )
                    .order_by(Candle.open_time.desc())
                    .limit(61)
                )

                rows = list(
                    (await session.scalars(statement)).all()
                )

                if len(rows) < 61:
                    return None

                snapshots = [
                    CandleSnapshot(
                        exchange=row.exchange,
                        market_type=row.market_type,
                        symbol=row.symbol,
                        interval="1m",
                        open_time=row.open_time,
                        close_time=row.close_time,
                        open=row.open,
                        high=row.high,
                        low=row.low,
                        close=row.close,
                        volume=row.volume,
                        quote_volume=row.quote_volume,
                        buy_volume=row.buy_volume,
                        sell_volume=row.sell_volume,
                        trade_count=row.trade_count,
                        is_finalized=row.is_finalized,
                    )
                    for row in reversed(rows)
                ]

                features = compute_market_features(snapshots)

                await upsert_feature(session, features)

                return features
