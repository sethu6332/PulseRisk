from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class BinanceSpotTrade(BaseModel):
    """Validated representation of a Binance Spot trade."""

    model_config = ConfigDict(
        extra="ignore",
        frozen=True,
    )

    exchange: Literal["binance"] = "binance"
    market_type: Literal["spot"] = "spot"

    event_type: Literal["trade"] = Field(validation_alias="e")
    event_time: datetime | None = Field(default=None, validation_alias="E")
    symbol: str = Field(validation_alias="s")
    trade_id: int = Field(validation_alias="t", ge=0)

    price: Decimal = Field(validation_alias="p", gt=0)
    quantity: Decimal = Field(validation_alias="q", gt=0)

    trade_time: datetime = Field(validation_alias="T")
    buyer_is_maker: bool = Field(validation_alias="m")

    @field_validator("event_time", "trade_time", mode="before")
    @classmethod
    def parse_exchange_timestamp(cls, value: object) -> datetime | None:
        if value is None:
            return None

        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("Timestamp must be integer milliseconds.")

        if value < 0:
            raise ValueError("Timestamp cannot be negative.")

        return datetime.fromtimestamp(value / 1000, tz=UTC)

    @field_validator("symbol")
    @classmethod
    def validate_symbol(cls, value: str) -> str:
        if not value or not value.isascii() or not value.isalnum():
            raise ValueError("Invalid trading symbol.")

        return value.upper()

    @property
    def event_id(self) -> str:
        return (
            f"{self.exchange}:{self.market_type}:"
            f"{self.symbol}:{self.trade_id}"
        )

    @property
    def aggressor_side(self) -> Literal["BUY", "SELL"]:
        return "SELL" if self.buyer_is_maker else "BUY"

    @property
    def quote_quantity(self) -> Decimal:
        return self.price * self.quantity
