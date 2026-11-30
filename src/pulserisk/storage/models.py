from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from pulserisk.storage.base import Base


class RawTrade(Base):
    """Persistent representation of a Binance Spot trade."""

    __tablename__ = "raw_trades"

    __table_args__ = (
        UniqueConstraint(
            "exchange",
            "market_type",
            "symbol",
            "trade_id",
            name="uq_raw_trades_exchange_market_symbol_trade",
        ),
        Index(
            "ix_raw_trades_symbol_trade_time",
            "symbol",
            "trade_time",
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
        autoincrement=True,
    )

    exchange: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )

    market_type: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )

    symbol: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    trade_id: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    event_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )

    event_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    trade_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    price: Mapped[Decimal] = mapped_column(
        Numeric(38, 18),
        nullable=False,
    )

    quantity: Mapped[Decimal] = mapped_column(
        Numeric(38, 18),
        nullable=False,
    )

    quote_quantity: Mapped[Decimal] = mapped_column(
        Numeric(38, 18),
        nullable=False,
    )

    buyer_is_maker: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
    )

    aggressor_side: Mapped[str] = mapped_column(
        String(4),
        nullable=False,
    )

    raw_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
    )

    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class Candle(Base):
    """Persistent OHLCV candle for multiple timeframes."""

    __tablename__ = "candles"

    __table_args__ = (
        UniqueConstraint(
            "exchange", "market_type", "symbol",
            "interval", "open_time",
            name="uq_candles_market_interval_open_time",
        ),
        CheckConstraint(
            "interval IN ('1m', '5m', '15m', '1h')",
            name="valid_interval",
        ),
        CheckConstraint(
            "high >= low AND high >= open AND high >= close "
            "AND low <= open AND low <= close",
            name="valid_ohlc",
        ),
        CheckConstraint(
            "volume >= 0 AND quote_volume >= 0 "
            "AND buy_volume >= 0 AND sell_volume >= 0 "
            "AND trade_count >= 0",
            name="valid_volume",
        ),
        Index(
            "ix_candles_symbol_interval_open_time",
            "symbol", "interval", "open_time",
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    market_type: Mapped[str] = mapped_column(String(16), nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False)

    open_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    close_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    open: Mapped[Decimal] = mapped_column(Numeric(38, 18), nullable=False)
    high: Mapped[Decimal] = mapped_column(Numeric(38, 18), nullable=False)
    low: Mapped[Decimal] = mapped_column(Numeric(38, 18), nullable=False)
    close: Mapped[Decimal] = mapped_column(Numeric(38, 18), nullable=False)

    volume: Mapped[Decimal] = mapped_column(Numeric(38, 18), nullable=False)
    quote_volume: Mapped[Decimal] = mapped_column(Numeric(38, 18), nullable=False)
    buy_volume: Mapped[Decimal] = mapped_column(Numeric(38, 18), nullable=False)
    sell_volume: Mapped[Decimal] = mapped_column(Numeric(38, 18), nullable=False)

    trade_count: Mapped[int] = mapped_column(BigInteger, nullable=False)

    is_finalized: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
