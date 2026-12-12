import logging
from collections.abc import Sequence
from datetime import datetime, timedelta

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

logger = logging.getLogger(__name__)


def _has_consecutive_minute_timestamps(open_times: Sequence[datetime]) -> bool:
    """Return whether timestamps form an exact 1m sequence."""
    return all(
        current - previous == timedelta(minutes=1)
        for previous, current in zip(open_times, open_times[1:], strict=False)
    )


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
        *,
        min_candle_open_time: datetime | None = None,
        after_feature_time: datetime | None = None,
    ) -> MarketFeatures | None:
        """Process the newest finalized 1m window if it belongs to this session."""
        for name, value in (
            ("min_candle_open_time", min_candle_open_time),
            ("after_feature_time", after_feature_time),
        ):
            if value is not None and (
                value.tzinfo is None or value.utcoffset() is None
            ):
                raise ValueError(f"{name} must be timezone-aware.")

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

                ordered_open_times = [row.open_time for row in reversed(rows)]
                if not _has_consecutive_minute_timestamps(ordered_open_times):
                    logger.warning(
                        "Skipping %s feature calculation: the latest 61 finalized "
                        "1m candles contain a timestamp gap. Kline REST backfill "
                        "must repair the missing minute(s) first.",
                        symbol.upper(),
                    )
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

                if (
                    min_candle_open_time is not None
                    and snapshots[-1].open_time < min_candle_open_time
                ):
                    return None

                features = compute_market_features(snapshots)
                if (
                    after_feature_time is not None
                    and features.feature_time <= after_feature_time
                ):
                    return None

                await upsert_feature(session, features)

                return features

    async def process_pending(
        self,
        symbol: str,
        *,
        min_candle_open_time: datetime,
        after_feature_time: datetime,
    ) -> list[MarketFeatures]:
        """Persist every newly finalized active-session feature in time order."""
        for name, value in (
            ("min_candle_open_time", min_candle_open_time),
            ("after_feature_time", after_feature_time),
        ):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be timezone-aware.")

        query_start = after_feature_time - timedelta(minutes=61)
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
                        Candle.open_time >= query_start,
                    )
                    .order_by(Candle.open_time.asc())
                )
                rows = list((await session.scalars(statement)).all())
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
                    for row in rows
                ]

                new_features: list[MarketFeatures] = []
                for end_index in range(60, len(snapshots)):
                    target = snapshots[end_index]
                    if target.open_time < min_candle_open_time:
                        continue
                    window = snapshots[end_index - 60 : end_index + 1]
                    if not _has_consecutive_minute_timestamps(
                        [candle.open_time for candle in window]
                    ):
                        continue
                    features = compute_market_features(window)
                    if features.feature_time <= after_feature_time:
                        continue
                    await upsert_feature(session, features)
                    new_features.append(features)

                return new_features
