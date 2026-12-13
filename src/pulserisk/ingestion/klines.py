import json
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from pulserisk.market.candles import CandleSnapshot

logger = logging.getLogger(__name__)

SUPPORTED_INTERVALS = {"1m", "5m", "15m", "1h"}


class InvalidKlineMessage(ValueError):
    """Raised when a Binance Kline payload is invalid."""


def _validated_symbol(symbol: str) -> str:
    normalized = symbol.upper()

    if not re.fullmatch(r"[A-Z0-9]{3,20}", normalized):
        raise InvalidKlineMessage(f"Invalid trading symbol: {symbol}")

    return normalized


def _decimal(value: object, field: str) -> Decimal:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise InvalidKlineMessage(f"Invalid Kline {field}.") from exc

    if not number.is_finite():
        raise InvalidKlineMessage(f"Kline {field} must be finite.")

    return number


def parse_kline_record(
    symbol: str,
    interval: str,
    record: object,
    *,
    finalized: bool | None = None,
) -> CandleSnapshot:
    """Convert a Binance REST /api/v3/klines row to a candle snapshot.

    Binance row indexes:
    0 open time, 1 open, 2 high, 3 low, 4 close, 5 base volume,
    6 close time, 7 quote volume, 8 trade count,
    9 taker-buy base volume, 10 taker-buy quote volume, 11 ignored.
    """
    normalized_symbol = _validated_symbol(symbol)

    if interval not in SUPPORTED_INTERVALS:
        raise InvalidKlineMessage(f"Unsupported Kline interval: {interval}")

    if not isinstance(record, (list, tuple)) or len(record) != 12:
        raise InvalidKlineMessage("A Binance Kline row must contain 12 fields.")

    open_ms = record[0]
    close_ms = record[6]

    if (
        isinstance(open_ms, bool)
        or not isinstance(open_ms, int)
        or isinstance(close_ms, bool)
        or not isinstance(close_ms, int)
        or open_ms < 0
        or close_ms < open_ms
    ):
        raise InvalidKlineMessage("Invalid Kline timestamps.")

    interval_ms = {
        "1m": 60_000,
        "5m": 300_000,
        "15m": 900_000,
        "1h": 3_600_000,
    }[interval]

    if close_ms - open_ms + 1 != interval_ms:
        raise InvalidKlineMessage("Kline timestamps do not match the interval.")

    open_price = _decimal(record[1], "open")
    high_price = _decimal(record[2], "high")
    low_price = _decimal(record[3], "low")
    close_price = _decimal(record[4], "close")
    volume = _decimal(record[5], "volume")
    quote_volume = _decimal(record[7], "quote volume")
    buy_volume = _decimal(record[9], "taker-buy base volume")

    raw_trade_count = record[8]
    if isinstance(raw_trade_count, bool):
        raise InvalidKlineMessage("Invalid Kline trade count.")

    try:
        trade_count = int(raw_trade_count)
    except (TypeError, ValueError) as exc:
        raise InvalidKlineMessage("Invalid Kline trade count.") from exc

    if (
        isinstance(raw_trade_count, float)
        or (isinstance(raw_trade_count, str) and not raw_trade_count.isdigit())
        or trade_count < 0
    ):
        raise InvalidKlineMessage("Invalid Kline trade count.")

    if min(open_price, high_price, low_price, close_price) <= 0:
        raise InvalidKlineMessage("Kline prices must be positive.")

    if (
        high_price < max(open_price, low_price, close_price)
        or low_price > min(open_price, high_price, close_price)
    ):
        raise InvalidKlineMessage("Kline OHLC values are inconsistent.")

    if volume < 0 or quote_volume < 0 or not 0 <= buy_volume <= volume:
        raise InvalidKlineMessage("Kline volume values are inconsistent.")

    open_time = datetime.fromtimestamp(open_ms / 1000, tz=UTC)
    close_time = datetime.fromtimestamp(close_ms / 1000, tz=UTC)

    if finalized is None:
        is_finalized = close_time < datetime.now(UTC)
    elif isinstance(finalized, bool):
        is_finalized = finalized
    else:
        raise InvalidKlineMessage("Kline finalization flag must be boolean.")

    return CandleSnapshot(
        exchange="binance",
        market_type="spot",
        symbol=normalized_symbol,
        interval=interval,  # type: ignore[arg-type]
        open_time=open_time,
        close_time=close_time,
        open=open_price,
        high=high_price,
        low=low_price,
        close=close_price,
        volume=volume,
        quote_volume=quote_volume,
        buy_volume=buy_volume,
        sell_volume=volume - buy_volume,
        trade_count=trade_count,
        is_finalized=is_finalized,
    )


def parse_kline_message(raw_message: str) -> CandleSnapshot:
    """Parse a Binance Spot WebSocket Kline event."""
    try:
        payload = json.loads(raw_message)
    except (json.JSONDecodeError, TypeError) as exc:
        raise InvalidKlineMessage("Malformed Kline JSON message.") from exc

    if not isinstance(payload, dict) or payload.get("e") != "kline":
        raise InvalidKlineMessage("Message is not a Binance Kline event.")

    kline = payload.get("k")
    if not isinstance(kline, dict):
        raise InvalidKlineMessage("Kline event is missing its kline payload.")

    symbol = payload.get("s")
    interval = kline.get("i")

    if kline.get("s", symbol) != symbol:
        raise InvalidKlineMessage("Kline symbols do not match.")

    required = ("t", "o", "h", "l", "c", "v", "T", "q", "n", "V", "Q", "x")
    if any(field not in kline for field in required):
        raise InvalidKlineMessage("Kline payload is missing required fields.")

    row = [
        kline["t"],
        kline["o"],
        kline["h"],
        kline["l"],
        kline["c"],
        kline["v"],
        kline["T"],
        kline["q"],
        kline["n"],
        kline["V"],
        kline["Q"],
        "0",
    ]

    return parse_kline_record(
        symbol,
        interval,
        row,
        finalized=kline["x"],
    )


class BinanceKlineStream:
    """Asynchronous client for Binance Spot Kline WebSocket streams."""

    BASE_URL = "wss://stream.binance.com:9443/ws"

    def __init__(self, symbol: str = "BTCUSDT", interval: str = "1m") -> None:
        self.symbol = _validated_symbol(symbol)

        if interval != "1m":
            raise ValueError("The live ingestion stream currently supports 1m only.")

        self.interval = interval

    @property
    def url(self) -> str:
        return f"{self.BASE_URL}/{self.symbol.lower()}@kline_{self.interval}"

    def messages(
        self,
        limit: int | None = None,
        *,
        on_connect: Callable[[], Awaitable[None]] | None = None,
    ) -> AsyncIterator[str]:
        if limit is not None and limit < 1:
            raise ValueError("Message limit must be positive.")
        return self._stream_messages(limit, on_connect)

    async def _stream_messages(
        self,
        limit: int | None,
        on_connect: Callable[[], Awaitable[None]] | None,
    ) -> AsyncIterator[str]:
        received = 0

        async for websocket in connect(
            self.url,
            open_timeout=10,
            ping_interval=20,
            ping_timeout=20,
            close_timeout=10,
        ):
            logger.info(
                "Connected to Binance %s Kline stream: %s",
                self.interval,
                self.symbol,
            )
            if on_connect is not None:
                await on_connect()

            try:
                async for message in websocket:
                    if not isinstance(message, str):
                        logger.warning("Received a non-text Kline WebSocket message.")
                        continue

                    yield message
                    received += 1

                    if limit is not None and received >= limit:
                        return

            except ConnectionClosed as exc:
                logger.warning("Kline WebSocket connection closed: %s", exc)
                continue
