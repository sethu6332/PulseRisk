from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from pulserisk.schemas.market import BinanceSpotTrade

SAMPLE_TRADE = {
    "e": "trade",
    "E": 1672515782136,
    "s": "BTCUSDT",
    "t": 12345,
    "p": "65000.50",
    "q": "0.002",
    "T": 1672515782136,
    "m": True,
    "M": True,
}


def test_valid_trade_event():
    trade = BinanceSpotTrade.model_validate(SAMPLE_TRADE)

    assert trade.symbol == "BTCUSDT"
    assert trade.price == Decimal("65000.50")
    assert trade.quantity == Decimal("0.002")
    assert trade.exchange == "binance"
    assert trade.market_type == "spot"


def test_trade_timestamp_is_utc():
    trade = BinanceSpotTrade.model_validate(SAMPLE_TRADE)

    assert trade.trade_time.tzinfo == UTC
    assert trade.trade_time == datetime.fromtimestamp(
        1672515782136 / 1000,
        tz=UTC,
    )


def test_event_id_is_deterministic():
    trade = BinanceSpotTrade.model_validate(SAMPLE_TRADE)

    assert trade.event_id == "binance:spot:BTCUSDT:12345"


def test_aggressor_side_sell():
    trade = BinanceSpotTrade.model_validate(SAMPLE_TRADE)

    assert trade.aggressor_side == "SELL"


def test_aggressor_side_buy():
    trade_data = SAMPLE_TRADE.copy()
    trade_data["m"] = False

    trade = BinanceSpotTrade.model_validate(trade_data)

    assert trade.aggressor_side == "BUY"


def test_quote_quantity():
    trade = BinanceSpotTrade.model_validate(SAMPLE_TRADE)

    assert trade.quote_quantity == Decimal("130.00100")


def test_zero_price_is_rejected():
    invalid_trade = SAMPLE_TRADE.copy()
    invalid_trade["p"] = "0"

    with pytest.raises(ValidationError):
        BinanceSpotTrade.model_validate(invalid_trade)


def test_invalid_timestamp_is_rejected():
    invalid_trade = SAMPLE_TRADE.copy()
    invalid_trade["E"] = "invalid"

    with pytest.raises(ValidationError):
        BinanceSpotTrade.model_validate(invalid_trade)


def test_historical_trade_without_event_time():
    payload = SAMPLE_TRADE.copy()
    payload.pop("E")

    trade = BinanceSpotTrade.model_validate(payload)

    assert trade.event_time is None
    assert trade.trade_time is not None
