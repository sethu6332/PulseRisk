from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from pulserisk.api.main import LIVE_PRICE_CACHE, market_overview
from pulserisk.ingestion.ticker import LivePrice

BASE = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


class FakeOverviewSession:
    def __init__(self, scalar_values):
        self.scalar_values = list(scalar_values)

    async def scalar(self, statement):
        return self.scalar_values.pop(0)


def make_candle(finalized=True):
    return SimpleNamespace(
        open_time=BASE,
        close_time=BASE + timedelta(minutes=1) - timedelta(milliseconds=1),
        open=100,
        high=110,
        low=95,
        close=107.5,
        volume=2.5,
        is_finalized=finalized,
    )


@pytest.mark.asyncio
async def test_overview_uses_kline_close_when_no_raw_trades_exist():
    LIVE_PRICE_CACHE.clear()
    session = FakeOverviewSession([
        make_candle(finalized=True),
        make_candle(finalized=True),
        None,
        None,
        0,
    ])

    result = await market_overview("btcusdt", session)

    assert result["symbol"] == "BTCUSDT"
    assert result["latest_trade_price"] == 107.5
    assert result["latest_trade_quantity"] is None
    assert result["latest_trade_side"] is None
    assert result["latest_price_source"] == "kline"
    assert result["latest_trade_time"] == make_candle().close_time


@pytest.mark.asyncio
async def test_overview_falls_back_to_raw_trade_when_no_candles_exist():
    LIVE_PRICE_CACHE.clear()
    trade_time = datetime.now(UTC) - timedelta(seconds=1)
    trade = SimpleNamespace(
        trade_time=trade_time,
        price=108.25,
        quantity=0.02,
        aggressor_side="BUY",
    )
    session = FakeOverviewSession([None, None, None, None, trade, 0])

    result = await market_overview("BTCUSDT", session)

    assert result["latest_trade_price"] == 108.25
    assert result["latest_trade_quantity"] == 0.02
    assert result["latest_trade_side"] == "BUY"
    assert result["latest_price_source"] == "raw_trade"
    assert result["latest_trade_time"] == trade_time


@pytest.mark.asyncio
async def test_overview_prefers_fresh_binance_ticker_price():
    ticker_time = datetime.now(UTC)
    LIVE_PRICE_CACHE.update(
        LivePrice(
            symbol="BTCUSDT",
            price=Decimal("109.75"),
            event_time=ticker_time,
        )
    )
    session = FakeOverviewSession([
        make_candle(finalized=True),
        make_candle(finalized=True),
        None,
        None,
        0,
    ])

    try:
        result = await market_overview("BTCUSDT", session)
    finally:
        LIVE_PRICE_CACHE.clear()

    assert result["latest_trade_price"] == 109.75
    assert result["latest_price_source"] == "binance_ticker"
    assert result["latest_trade_time"] == ticker_time
