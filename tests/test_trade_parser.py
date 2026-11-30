import json
from decimal import Decimal

import pytest

from pulserisk.ingestion.parser import (
    InvalidTradeMessage,
    parse_trade_message,
)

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


def test_parse_valid_trade():
    trade, payload = parse_trade_message(
        json.dumps(SAMPLE_TRADE)
    )

    assert trade.symbol == "BTCUSDT"
    assert trade.price == Decimal("65000.50")
    assert payload == SAMPLE_TRADE


def test_preserve_original_payload():
    trade, payload = parse_trade_message(
        json.dumps(SAMPLE_TRADE)
    )

    assert payload["t"] == trade.trade_id
    assert payload["p"] == "65000.50"


def test_reject_malformed_json():
    with pytest.raises(InvalidTradeMessage):
        parse_trade_message("{invalid json")


def test_reject_non_object_json():
    with pytest.raises(InvalidTradeMessage):
        parse_trade_message('["not", "a", "trade"]')


def test_reject_invalid_trade():
    invalid_payload = SAMPLE_TRADE.copy()
    invalid_payload["p"] = "0"

    with pytest.raises(InvalidTradeMessage):
        parse_trade_message(json.dumps(invalid_payload))
