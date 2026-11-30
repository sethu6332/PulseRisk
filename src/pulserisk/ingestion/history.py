import re
from collections.abc import AsyncIterator
from typing import Any

import httpx

from pulserisk.schemas.market import BinanceSpotTrade


class BinanceHistoricalTradeClient:
    """Fetch individual historical Binance Spot trades."""

    BASE_URL = "https://api.binance.com/api/v3/historicalTrades"

    def __init__(
        self,
        timeout: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.timeout = timeout
        self.transport = transport

    def iter_pages(
        self,
        symbol: str,
        from_id: int,
        limit: int = 1000,
    ) -> AsyncIterator[list[dict[str, Any]]]:
        """Validate arguments before starting asynchronous iteration."""

        symbol = symbol.upper()

        if not re.fullmatch(r"[A-Z0-9]{3,20}", symbol):
            raise ValueError("Invalid trading symbol.")

        if isinstance(from_id, bool) or not isinstance(from_id, int):
            raise ValueError("from_id must be an integer.")

        if from_id < 0:
            raise ValueError("from_id cannot be negative.")

        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit must be an integer.")

        if not 1 <= limit <= 1000:
            raise ValueError("Limit must be between 1 and 1000.")

        return self._fetch_pages(symbol, from_id, limit)

    async def _fetch_pages(
        self,
        symbol: str,
        from_id: int,
        limit: int,
    ) -> AsyncIterator[list[dict[str, Any]]]:
        """Fetch historical trades using fromId pagination."""

        cursor = from_id

        async with httpx.AsyncClient(
            timeout=self.timeout,
            transport=self.transport,
        ) as client:

            while True:
                response = await client.get(
                    self.BASE_URL,
                    params={
                        "symbol": symbol,
                        "fromId": cursor,
                        "limit": limit,
                    },
                )

                response.raise_for_status()
                records = response.json()

                if not isinstance(records, list):
                    raise ValueError("Unexpected Binance response.")

                if not records:
                    return

                ids = [record["id"] for record in records]

                if not all(
                    isinstance(value, int) and not isinstance(value, bool)
                    for value in ids
                ):
                    raise ValueError("Invalid trade IDs in response.")

                if (
                    ids != sorted(ids)
                    or len(ids) != len(set(ids))
                    or ids[0] < cursor
                ):
                    raise ValueError("Unexpected trade ID ordering.")

                yield records

                if len(records) < limit:
                    return

                next_cursor = ids[-1] + 1

                if next_cursor <= cursor:
                    raise ValueError("Historical pagination did not advance.")

                cursor = next_cursor


def historical_trade_to_event(
    symbol: str,
    record: dict[str, Any],
) -> tuple[BinanceSpotTrade, dict[str, Any]]:
    """Normalize a historical trade into our standard schema."""

    required = {
        "id",
        "price",
        "qty",
        "quoteQty",
        "time",
        "isBuyerMaker",
        "isBestMatch",
    }

    if not required.issubset(record):
        raise ValueError("Historical trade is missing required fields.")

    event = {
        "e": "trade",
        "E": None,
        "s": symbol.upper(),
        "t": record["id"],
        "p": record["price"],
        "q": record["qty"],
        "T": record["time"],
        "m": record["isBuyerMaker"],
        "M": record["isBestMatch"],
    }

    trade = BinanceSpotTrade.model_validate(event)

    stored_payload = {
        **event,
        "_source": "historical_rest",
        "_original": record,
    }

    return trade, stored_payload
