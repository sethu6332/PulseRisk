from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

import httpx

from pulserisk.market.candles import CandleSnapshot


class BinanceCandleHistory:
    """Download historical Binance Spot klines."""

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
    ):
        self.transport = transport

    def iter_candles(
        self,
        symbol: str,
        interval: str,
        start_ms: int,
        end_ms: int,
    ) -> AsyncIterator[list[CandleSnapshot]]:
        if interval not in self.INTERVAL_MS:
            raise ValueError("Unsupported interval.")

        if start_ms < 0 or end_ms < start_ms:
            raise ValueError("Invalid historical time range.")

        return self._fetch(
            symbol.upper(), interval, start_ms, end_ms
        )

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
                    raise ValueError("Invalid Binance kline response.")

                if not records:
                    return

                candles = []

                for row in records:
                    if not isinstance(row, list) or len(row) != 12:
                        raise ValueError("Invalid kline record.")

                    open_ms = row[0]
                    close_ms = row[6]

                    if (
                        isinstance(open_ms, bool)
                        or not isinstance(open_ms, int)
                        or isinstance(close_ms, bool)
                        or not isinstance(close_ms, int)
                    ):
                        raise ValueError("Invalid kline timestamps.")

                    volume = Decimal(row[5])
                    buy_volume = Decimal(row[9])

                    if volume < 0 or not 0 <= buy_volume <= volume:
                        raise ValueError("Invalid kline volume.")

                    candles.append(
                        CandleSnapshot(
                            exchange="binance",
                            market_type="spot",
                            symbol=symbol,
                            interval=interval,
                            open_time=datetime.fromtimestamp(
                                open_ms / 1000, tz=UTC
                            ),
                            close_time=datetime.fromtimestamp(
                                close_ms / 1000, tz=UTC
                            ),
                            open=Decimal(row[1]),
                            high=Decimal(row[2]),
                            low=Decimal(row[3]),
                            close=Decimal(row[4]),
                            volume=volume,
                            quote_volume=Decimal(row[7]),
                            buy_volume=buy_volume,
                            sell_volume=volume - buy_volume,
                            trade_count=int(row[8]),
                            is_finalized=(
                                close_ms < int(
                                    datetime.now(UTC).timestamp() * 1000
                                )
                            ),
                        )
                    )

                yield candles

                last_open = records[-1][0]
                next_cursor = last_open + interval_ms

                if next_cursor <= cursor or next_cursor > end_ms:
                    return

                cursor = next_cursor

                if len(records) < 1000:
                    return
