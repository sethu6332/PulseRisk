from pulserisk.schemas.market import BinanceSpotTrade
from pulserisk.storage.database import SessionFactory
from pulserisk.storage.repository import (
    get_recent_trades,
    get_trade,
    insert_trade,
    insert_trades,
)


def create_trade(
    trade_id: int,
    timestamp: int,
) -> tuple[BinanceSpotTrade, dict]:
    """Create a deterministic test trade."""

    payload = {
        "e": "trade",
        "E": timestamp,
        "s": "PULSETESTUSDT",
        "t": trade_id,
        "p": "65000.50",
        "q": "0.002",
        "T": timestamp,
        "m": True,
        "M": True,
    }

    return (
        BinanceSpotTrade.model_validate(payload),
        payload,
    )


async def test_insert_and_retrieve_trade():
    async with SessionFactory() as session:
        try:
            trade, payload = create_trade(
                91000001,
                1672515782136,
            )

            inserted = await insert_trade(
                session, trade, payload
            )

            duplicate = await insert_trade(
                session, trade, payload
            )

            retrieved = await get_trade(
                session,
                symbol="PULSETESTUSDT",
                trade_id=91000001,
            )

            assert inserted is True
            assert duplicate is False
            assert retrieved is not None
            assert retrieved.price == trade.price
            assert retrieved.raw_payload == payload

        finally:
            await session.rollback()


async def test_insert_multiple_trades():
    async with SessionFactory() as session:
        try:
            trades = [
                create_trade(91000002, 1672515782136),
                create_trade(91000003, 1672515783136),
            ]

            inserted_count = await insert_trades(
                session, trades
            )

            assert inserted_count == 2

        finally:
            await session.rollback()


async def test_empty_batch_returns_zero():
    async with SessionFactory() as session:
        try:
            inserted_count = await insert_trades(
                session, []
            )

            assert inserted_count == 0

        finally:
            await session.rollback()


async def test_recent_trades_are_ordered():
    async with SessionFactory() as session:
        try:
            trades = [
                create_trade(91000004, 1672515782136),
                create_trade(91000005, 1672515783136),
            ]

            await insert_trades(session, trades)

            recent = await get_recent_trades(
                session,
                symbol="PULSETESTUSDT",
                limit=10,
            )

            assert len(recent) == 2
            assert recent[0].trade_id == 91000005
            assert recent[1].trade_id == 91000004

        finally:
            await session.rollback()
