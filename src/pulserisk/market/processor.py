from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pulserisk.market.candles import (
    INTERVAL_SECONDS,
    CandleSnapshot,
    _floor_time,
    aggregate_minutes,
    aggregate_trades_to_1m,
)
from pulserisk.schemas.market import BinanceSpotTrade
from pulserisk.storage.candle_repository import upsert_candles
from pulserisk.storage.database import SessionFactory
from pulserisk.storage.models import Candle, RawTrade


class CandleProcessor:
    """Build and persist market candle timeframes."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] = SessionFactory,
    ) -> None:
        self.session_factory = session_factory

    async def process_minute_candles(
        self,
        minute_candles: Sequence[CandleSnapshot],
    ) -> dict[str, int]:
        """Persist Binance 1m Klines and derive higher timeframes from them.

        This path intentionally reads only the candles table. It is used by
        Kline ingestion and does not require raw_trades to be populated.
        """
        counts = {"1m": 0, "5m": 0, "15m": 0, "1h": 0}

        if not minute_candles:
            return counts

        if any(candle.interval != "1m" for candle in minute_candles):
            raise ValueError("Kline processing accepts only 1m candles.")

        identities = {
            (candle.exchange, candle.market_type, candle.symbol)
            for candle in minute_candles
        }
        if len(identities) != 1:
            raise ValueError("A candle batch must contain one market.")

        open_times = [candle.open_time for candle in minute_candles]
        if len(open_times) != len(set(open_times)):
            raise ValueError("A candle batch cannot contain duplicate minutes.")

        exchange, market_type, symbol = next(iter(identities))

        async with self.session_factory() as session:
            async with session.begin():
                counts["1m"] = await upsert_candles(session, minute_candles)

                for interval in ("5m", "15m", "1h"):
                    interval_opens = sorted({
                        _floor_time(candle.open_time, interval)
                        for candle in minute_candles
                    })

                    for interval_open in interval_opens:
                        interval_end = interval_open + timedelta(
                            seconds=INTERVAL_SECONDS[interval]
                        )
                        statement = (
                            select(Candle)
                            .where(
                                Candle.exchange == exchange,
                                Candle.market_type == market_type,
                                Candle.symbol == symbol,
                                Candle.interval == "1m",
                                Candle.open_time >= interval_open,
                                Candle.open_time < interval_end,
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

                        aggregated = aggregate_minutes(snapshots, interval)
                        if aggregated:
                            counts[interval] += await upsert_candles(
                                session,
                                aggregated,
                            )

        return counts

    async def process_minute_candle(
        self,
        minute_candle: CandleSnapshot,
    ) -> dict[str, int]:
        """Persist one live or finalized 1m Kline and refresh its rollups."""
        return await self.process_minute_candles([minute_candle])

    async def process_minute(
        self,
        symbol: str,
        timestamp: datetime,
    ) -> dict[str, int]:
        """Recalculate one minute and its higher timeframes from raw trades.

        Retained for compatibility with the original raw-trade ingestion path.
        New Kline ingestion uses process_minute_candles instead.
        """
        if timestamp.tzinfo is None:
            raise ValueError("Timestamp must be timezone-aware.")

        minute_open = _floor_time(timestamp, "1m")
        minute_end = minute_open + timedelta(minutes=1)
        finalized = minute_end <= datetime.now(UTC)
        symbol = symbol.upper()
        counts = {"1m": 0, "5m": 0, "15m": 0, "1h": 0}

        async with self.session_factory() as session:
            async with session.begin():
                statement = (
                    select(RawTrade)
                    .where(
                        RawTrade.exchange == "binance",
                        RawTrade.market_type == "spot",
                        RawTrade.symbol == symbol,
                        RawTrade.trade_time >= minute_open,
                        RawTrade.trade_time < minute_end,
                    )
                    .order_by(RawTrade.trade_time, RawTrade.trade_id)
                )
                raw_trades = list((await session.scalars(statement)).all())

                if not raw_trades:
                    return counts

                trades = [
                    BinanceSpotTrade.model_validate(row.raw_payload)
                    for row in raw_trades
                ]
                minute_candles = aggregate_trades_to_1m(
                    trades,
                    finalized=finalized,
                )
                counts["1m"] = await upsert_candles(session, minute_candles)

                for interval in ("5m", "15m", "1h"):
                    interval_open = _floor_time(minute_open, interval)
                    interval_end = interval_open + timedelta(
                        seconds=INTERVAL_SECONDS[interval]
                    )
                    query = (
                        select(Candle)
                        .where(
                            Candle.exchange == "binance",
                            Candle.market_type == "spot",
                            Candle.symbol == symbol,
                            Candle.interval == "1m",
                            Candle.open_time >= interval_open,
                            Candle.open_time < interval_end,
                        )
                        .order_by(Candle.open_time)
                    )
                    rows = list((await session.scalars(query)).all())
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
                    aggregated = aggregate_minutes(snapshots, interval)

                    if aggregated:
                        counts[interval] = await upsert_candles(
                            session,
                            aggregated,
                        )

        return counts
