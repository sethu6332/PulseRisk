import json
from typing import Any

from pydantic import ValidationError

from pulserisk.schemas.market import BinanceSpotTrade


class InvalidTradeMessage(ValueError):
    """Raised when an incoming trade message is invalid."""


def parse_trade_message(
    raw_message: str,
) -> tuple[BinanceSpotTrade, dict[str, Any]]:
    """Parse and validate a raw Binance JSON trade message."""

    try:
        payload = json.loads(raw_message)
    except json.JSONDecodeError as exc:
        raise InvalidTradeMessage("Malformed JSON message.") from exc

    if not isinstance(payload, dict):
        raise InvalidTradeMessage("Trade message must be a JSON object.")

    try:
        trade = BinanceSpotTrade.model_validate(payload)
    except ValidationError as exc:
        raise InvalidTradeMessage("Invalid Binance trade event.") from exc

    return trade, payload
