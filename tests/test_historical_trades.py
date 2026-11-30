import httpx
import pytest

from pulserisk.ingestion.history import (
    BinanceHistoricalTradeClient,
    historical_trade_to_event,
)


def make_record(trade_id: int) -> dict:
    return {
        "id": trade_id,
        "price": "65000.50",
        "qty": "0.002",
        "quoteQty": "130.001",
        "time": 1672515782136,
        "isBuyerMaker": True,
        "isBestMatch": True,
    }


def test_historical_trade_conversion():
    original = make_record(100)

    trade, payload = historical_trade_to_event(
        "BTCUSDT",
        original,
    )

    assert trade.trade_id == 100
    assert trade.event_time is None
    assert trade.aggressor_side == "SELL"
    assert payload["_original"] == original


def test_historical_trade_preserves_original_data():
    original = make_record(101)

    _, payload = historical_trade_to_event(
        "BTCUSDT",
        original,
    )

    assert payload["_source"] == "historical_rest"
    assert payload["_original"]["quoteQty"] == "130.001"


def test_missing_historical_field_is_rejected():
    record = make_record(102)
    record.pop("quoteQty")

    with pytest.raises(ValueError):
        historical_trade_to_event("BTCUSDT", record)


def test_invalid_pagination_parameters():
    client = BinanceHistoricalTradeClient()

    with pytest.raises(ValueError):
        client.iter_pages("BTCUSDT", 100, limit=1001)

    with pytest.raises(ValueError):
        client.iter_pages("BTCUSDT", -1)


@pytest.mark.asyncio
async def test_historical_pagination():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(dict(request.url.params))

        from_id = int(request.url.params["fromId"])

        if from_id == 100:
            return httpx.Response(
                200,
                json=[make_record(100), make_record(101)],
            )

        return httpx.Response(
            200,
            json=[make_record(102)],
        )

    client = BinanceHistoricalTradeClient(
        transport=httpx.MockTransport(handler)
    )

    pages = [
        page async for page in client.iter_pages(
            "BTCUSDT",
            from_id=100,
            limit=2,
        )
    ]

    assert len(pages) == 2
    assert [r["id"] for page in pages for r in page] == [
        100, 101, 102
    ]

    assert requests[0]["fromId"] == "100"
    assert requests[1]["fromId"] == "102"
