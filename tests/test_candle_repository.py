from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from pulserisk.market.candles import CandleSnapshot
from pulserisk.storage.candle_repository import (
    get_candle,
    get_recent_candles,
    upsert_candle,
    upsert_candles,
)
from pulserisk.storage.database import SessionFactory


def make_candle(
    interval: str = "1m",
    minute: int = 0,
    finalized: bool = False,
    close: str = "105",
) -> CandleSnapshot:
    start = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(
        minutes=minute
    )

    return CandleSnapshot(
        exchange="binance",
        market_type="spot",
        symbol="PULSECANDLEUSDT",
        interval=interval,
        open_time=start,
        close_time=start + timedelta(minutes=1) - timedelta(milliseconds=1),
        open=Decimal("100"),
        high=Decimal("110"),
        low=Decimal("95"),
        close=Decimal(close),
        volume=Decimal("5"),
        quote_volume=Decimal("500"),
        buy_volume=Decimal("3"),
        sell_volume=Decimal("2"),
        trade_count=10,
        is_finalized=finalized,
    )


async def test_insert_and_retrieve_candle():
    async with SessionFactory() as session:
        try:
            candle = make_candle()

            inserted = await upsert_candle(session, candle)

            retrieved = await get_candle(
                session,
                "PULSECANDLEUSDT",
                "1m",
                candle.open_time,
            )

            assert inserted is True
            assert retrieved is not None
            assert retrieved.close == Decimal("105")

        finally:
            await session.rollback()


async def test_upsert_updates_provisional_candle():
    async with SessionFactory() as session:
        try:
            candle = make_candle(close="105")
            await upsert_candle(session, candle)

            updated = make_candle(close="108")
            result = await upsert_candle(session, updated)

            retrieved = await get_candle(
                session,
                "PULSECANDLEUSDT",
                "1m",
                candle.open_time,
            )

            assert result is True
            assert retrieved.close == Decimal("108")

        finally:
            await session.rollback()


async def test_finalized_candle_is_not_overwritten_by_provisional():
    async with SessionFactory() as session:
        try:
            candle = make_candle(finalized=True, close="105")
            await upsert_candle(session, candle)

            provisional = make_candle(
                finalized=False,
                close="108",
            )

            result = await upsert_candle(session, provisional)

            retrieved = await get_candle(
                session,
                "PULSECANDLEUSDT",
                "1m",
                candle.open_time,
            )

            assert result is False
            assert retrieved.is_finalized is True
            assert retrieved.close == Decimal("105")

        finally:
            await session.rollback()


async def test_batch_candle_insertion():
    async with SessionFactory() as session:
        try:
            candles = [
                make_candle(minute=0),
                make_candle(minute=1),
            ]

            inserted = await upsert_candles(session, candles)

            assert inserted == 2

        finally:
            await session.rollback()


async def test_duplicate_keys_in_batch_are_rejected():
    async with SessionFactory() as session:
        candles = [
            make_candle(minute=0),
            make_candle(minute=0),
        ]

        with pytest.raises(ValueError):
            await upsert_candles(session, candles)


async def test_recent_candle_limit_validation():
    async with SessionFactory() as session:
        with pytest.raises(ValueError):
            await get_recent_candles(
                session,
                "PULSECANDLEUSDT",
                "1m",
                limit=0,
            )
