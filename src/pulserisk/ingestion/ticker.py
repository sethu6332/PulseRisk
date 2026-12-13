import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

logger = logging.getLogger(__name__)


class InvalidTickerMessage(ValueError):
    """Raised when a Binance ticker event is invalid."""


@dataclass(frozen=True)
class LivePrice:
    symbol: str
    price: Decimal
    event_time: datetime


def parse_ticker_message(raw_message: str) -> LivePrice:
    """Parse a Binance individual-symbol 24hr ticker WebSocket event."""
    try:
        payload = json.loads(raw_message)
    except (json.JSONDecodeError, TypeError) as exc:
        raise InvalidTickerMessage("Malformed ticker JSON message.") from exc

    if not isinstance(payload, dict) or payload.get("e") != "24hrTicker":
        raise InvalidTickerMessage("Message is not a Binance 24hr ticker event.")

    symbol = payload.get("s")
    if not isinstance(symbol, str) or not re.fullmatch(r"[A-Z0-9]{3,20}", symbol):
        raise InvalidTickerMessage("Invalid ticker symbol.")

    event_ms = payload.get("E")
    if (
        isinstance(event_ms, bool)
        or not isinstance(event_ms, int)
        or event_ms < 0
    ):
        raise InvalidTickerMessage("Invalid ticker event timestamp.")

    try:
        price = Decimal(str(payload.get("c")))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise InvalidTickerMessage("Invalid ticker last price.") from exc

    if not price.is_finite() or price <= 0:
        raise InvalidTickerMessage("Ticker last price must be positive and finite.")

    return LivePrice(
        symbol=symbol,
        price=price,
        event_time=datetime.fromtimestamp(event_ms / 1000, tz=UTC),
    )


class LivePriceCache:
    """Small in-process cache for the latest Binance ticker event per symbol."""

    def __init__(self) -> None:
        self._prices: dict[str, LivePrice] = {}

    def update(self, price: LivePrice) -> None:
        self._prices[price.symbol.upper()] = price

    def latest(self, symbol: str) -> LivePrice | None:
        return self._prices.get(symbol.upper())

    def get_fresh(
        self,
        symbol: str,
        *,
        max_age: timedelta = timedelta(seconds=5),
        now: datetime | None = None,
    ) -> LivePrice | None:
        """Return a recent value, rejecting stale or future-dated events."""
        price = self.latest(symbol)
        if price is None:
            return None

        current_time = now or datetime.now(UTC)
        if current_time.tzinfo is None:
            raise ValueError("Current time must be timezone-aware.")

        age = current_time.astimezone(UTC) - price.event_time
        if age < timedelta(0) or age > max_age:
            return None

        return price

    def clear(self) -> None:
        self._prices.clear()


class BinanceTickerStream:
    """Asynchronous Binance Spot individual-symbol ticker stream."""

    BASE_URL = "wss://stream.binance.com:9443/ws"

    def __init__(self, symbol: str = "BTCUSDT") -> None:
        normalized = symbol.upper()
        if not re.fullmatch(r"[A-Z0-9]{3,20}", normalized):
            raise ValueError(f"Invalid trading symbol: {symbol}")
        self.symbol = normalized

    @property
    def url(self) -> str:
        return f"{self.BASE_URL}/{self.symbol.lower()}@ticker"

    def messages(self) -> AsyncIterator[str]:
        return self._stream_messages()

    async def _stream_messages(self) -> AsyncIterator[str]:
        async for websocket in connect(
            self.url,
            open_timeout=10,
            ping_interval=20,
            ping_timeout=20,
            close_timeout=10,
        ):
            logger.info("Connected to Binance live ticker: %s", self.symbol)

            try:
                async for message in websocket:
                    if isinstance(message, str):
                        yield message
                    else:
                        logger.warning("Received non-text ticker WebSocket message.")
            except ConnectionClosed as exc:
                logger.warning("Binance ticker connection closed: %s", exc)
                continue


async def run_live_price_feed(
    stream: BinanceTickerStream,
    cache: LivePriceCache,
    *,
    on_observation: Callable[[], None] | None = None,
) -> None:
    """Continuously refresh the cache and retry after unexpected failures."""
    while True:
        try:
            async for raw_message in stream.messages():
                try:
                    price = parse_ticker_message(raw_message)
                except InvalidTickerMessage as exc:
                    logger.warning("Rejected Binance ticker event: %s", exc)
                    continue

                if price.symbol != stream.symbol:
                    logger.warning(
                        "Ignoring ticker for unexpected symbol: %s",
                        price.symbol,
                    )
                    continue

                cache.update(price)
                if on_observation is not None:
                    on_observation()

        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Binance live ticker feed failed; reconnecting.")
            await asyncio.sleep(2)
