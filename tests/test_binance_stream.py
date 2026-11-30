import pytest

from pulserisk.ingestion.binance import BinanceTradeStream


def test_default_symbol():
    stream = BinanceTradeStream()

    assert stream.symbol == "BTCUSDT"


def test_stream_url():
    stream = BinanceTradeStream("BTCUSDT")

    assert stream.url == (
        "wss://stream.binance.com:9443/ws/btcusdt@trade"
    )


def test_symbol_is_normalized():
    stream = BinanceTradeStream("ethusdt")

    assert stream.symbol == "ETHUSDT"
    assert stream.url.endswith("/ethusdt@trade")


@pytest.mark.parametrize(
    "symbol",
    ["", "BTC-USDT", "BTC USDT", "BTC/USDT"],
)
def test_invalid_symbol_is_rejected(symbol):
    with pytest.raises(ValueError):
        BinanceTradeStream(symbol)


def test_invalid_message_limit_is_rejected():
    stream = BinanceTradeStream()

    with pytest.raises(ValueError):
        stream.messages(limit=0)
