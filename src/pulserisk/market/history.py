import re
from collections.abc import AsyncIterator

import httpx

from pulserisk.ingestion.klines import parse_kline_record
from pulserisk.market.candles import CandleSnapshot


class BinanceCandleHistory:
    """Download historical Binance Spot klines using REST pagination."""

    BASE_URL = "https://api.binance.com/api/v3/klines"

    INTERVAL_MS = {
        "1m": 60_000,
        "5m": 300_000,
        "15m": 900_000,
        "1h": 3_600_000,
    }

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.transport = transport

    def iter_candles(
        self,
        symbol: str,
        interval: str,
        start_ms: int,
        end_ms: int,
    ) -> AsyncIterator[list[CandleSnapshot]]:
        symbol = symbol.upper()

        if not re.fullmatch(r"[A-Z0-9]{3,20}", symbol):
            raise ValueError("Invalid trading symbol.")

        if interval not in self.INTERVAL_MS:
            raise ValueError("Unsupported interval.")

        if (
            isinstance(start_ms, bool)
            or isinstance(end_ms, bool)
            or not isinstance(start_ms, int)
            or not isinstance(end_ms, int)
            or start_ms < 0
            or end_ms < start_ms
        ):
            raise ValueError("Invalid historical time range.")

        return self._fetch(symbol, interval, start_ms, end_ms)

    async def _fetch(
        self,
        symbol: str,
        interval: str,
        start_ms: int,
        end_ms: int,
    ) -> AsyncIterator[list[CandleSnapshot]]:
        cursor = start_ms
        interval_ms = self.INTERVAL_MS[interval]

        async with httpx.AsyncClient(
            timeout=20,
            transport=self.transport,
        ) as client:
            while cursor <= end_ms:
                response = await client.get(
                    self.BASE_URL,
                    params={
                        "symbol": symbol,
                        "interval": interval,
                        "startTime": cursor,
                        "endTime": end_ms,
                        "limit": 1000,
                    },
                )
                response.raise_for_status()
                records = response.json()

                if not isinstance(records, list):
                    raise ValueError("Invalid Binance Kline response.")

                if not records:
                    return

                candles = [
                    parse_kline_record(symbol, interval, row)
                    for row in records
                ]

                open_times = [candle.open_time for candle in candles]
                if open_times != sorted(set(open_times)):
                    raise ValueError("Binance Kline timestamps are not ordered.")

                yield candles

                next_cursor = int(records[-1][0]) + interval_ms
                if next_cursor <= cursor or next_cursor > end_ms:
                    return

                cursor = next_cursor

                if len(records) < 1000:
                    return
