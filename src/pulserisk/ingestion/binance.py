import logging
import re
from collections.abc import AsyncIterator

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

logger = logging.getLogger(__name__)


class BinanceTradeStream:
    """Asynchronous client for Binance Spot trade streams."""

    BASE_URL = "wss://stream.binance.com:9443/ws"

    def __init__(self, symbol: str = "BTCUSDT") -> None:
        normalized_symbol = symbol.upper()

        if not re.fullmatch(r"[A-Z0-9]{3,20}", normalized_symbol):
            raise ValueError(f"Invalid trading symbol: {symbol}")

        self.symbol = normalized_symbol

    @property
    def url(self) -> str:
        """Build the raw trade stream URL."""
        return f"{self.BASE_URL}/{self.symbol.lower()}@trade"

    def messages(
        self,
        limit: int | None = None,
    ) -> AsyncIterator[str]:
        """Validate arguments and return the asynchronous message stream."""

        if limit is not None and limit < 1:
            raise ValueError("Message limit must be positive.")

        return self._stream_messages(limit)

    async def _stream_messages(
        self,
        limit: int | None,
    ) -> AsyncIterator[str]:
        """Receive raw JSON messages with automatic reconnection."""

        received = 0

        async for websocket in connect(
            self.url,
            open_timeout=10,
            ping_interval=20,
            ping_timeout=20,
            close_timeout=10,
        ):
            logger.info(
                "Connected to Binance trade stream: %s",
                self.symbol,
            )

            try:
                async for message in websocket:
                    if not isinstance(message, str):
                        logger.warning(
                            "Received a non-text WebSocket message."
                        )
                        continue

                    yield message
                    received += 1

                    if limit is not None and received >= limit:
                        logger.info(
                            "Received message limit: %s",
                            limit,
                        )
                        return

            except ConnectionClosed as exc:
                logger.warning(
                    "WebSocket connection closed: %s",
                    exc,
                )
                continue
