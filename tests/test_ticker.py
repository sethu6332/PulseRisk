import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from pulserisk.ingestion.ticker import (
    BinanceTickerStream,
    InvalidTickerMessage,
    LivePrice,
    LivePriceCache,
    parse_ticker_message,
)


def ticker_payload(
    *,
    symbol="BTCUSDT",
    price="65000.25",
    event_ms=1797033600000,
):
    return {
        "e": "24hrTicker",
        "E": event_ms,
        "s": symbol,
        "c": price,
    }


def test_parse_binance_ticker_last_price():
    event = parse_ticker_message(json.dumps(ticker_payload()))

    assert event.symbol == "BTCUSDT"
    assert event.price == Decimal("65000.25")
    assert event.event_time == datetime.fromtimestamp(
        1797033600,
        tz=UTC,
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"e": "trade", "s": "BTCUSDT", "E": 1000, "c": "100"},
        ticker_payload(price="0"),
        ticker_payload(price="NaN"),
        ticker_payload(symbol="BTC-USDT"),
        {**ticker_payload(), "E": True},
    ],
)
def test_invalid_ticker_payloads_are_rejected(payload):
    with pytest.raises(InvalidTickerMessage):
        parse_ticker_message(json.dumps(payload))


def test_ticker_stream_uses_one_second_symbol_ticker():
    stream = BinanceTickerStream("btcusdt")

    assert stream.symbol == "BTCUSDT"
    assert stream.url.endswith("/btcusdt@ticker")

    with pytest.raises(ValueError):
        BinanceTickerStream("BTC-USDT")


def test_live_price_cache_rejects_stale_and_future_events():
    cache = LivePriceCache()
    now = datetime.now(UTC)
    cache.update(
        LivePrice(
            symbol="BTCUSDT",
            price=Decimal("65000"),
            event_time=now - timedelta(seconds=2),
        )
    )

    assert cache.get_fresh("BTCUSDT", now=now) is not None
    assert cache.get_fresh(
        "BTCUSDT",
        max_age=timedelta(seconds=1),
        now=now,
    ) is None

    cache.update(
        LivePrice(
            symbol="BTCUSDT",
            price=Decimal("65001"),
            event_time=now + timedelta(seconds=1),
        )
    )
    assert cache.get_fresh("BTCUSDT", now=now) is None
