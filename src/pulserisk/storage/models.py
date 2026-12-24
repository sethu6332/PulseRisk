from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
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
            "exchange",
            "market_type",
            "symbol",
            "interval",
            "open_time",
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
            "symbol",
            "interval",
            "open_time",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    market_type: Mapped[str] = mapped_column(String(16), nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False)

    open_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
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


class MarketFeatureRecord(Base):
    """Persisted market feature vector."""

    __tablename__ = "market_features"

    __table_args__ = (
        UniqueConstraint(
            "exchange",
            "market_type",
            "symbol",
            "feature_time",
            "feature_version",
            name="uq_market_features_identity",
        ),
        CheckConstraint(
            "volatility_5m >= 0 AND volatility_15m >= 0 "
            "AND volatility_1h >= 0 "
            "AND relative_volume_1m >= 0 "
            "AND trade_count_ratio >= 0",
            name="valid_feature_ranges",
        ),
        CheckConstraint(
            "volume_imbalance_1m BETWEEN -1 AND 1",
            name="valid_volume_imbalance",
        ),
        Index(
            "ix_market_features_symbol_time",
            "symbol",
            "feature_time",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False, default="binance")
    market_type: Mapped[str] = mapped_column(String(16), nullable=False, default="spot")
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    feature_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    feature_version: Mapped[str] = mapped_column(String(16), nullable=False)

    log_return_1m: Mapped[float] = mapped_column(Float, nullable=False)
    volatility_5m: Mapped[float] = mapped_column(Float, nullable=False)
    volatility_15m: Mapped[float] = mapped_column(Float, nullable=False)
    volatility_1h: Mapped[float] = mapped_column(Float, nullable=False)
    return_1h: Mapped[float] = mapped_column(Float, nullable=False)
    relative_volume_1m: Mapped[float] = mapped_column(Float, nullable=False)
    volume_imbalance_1m: Mapped[float] = mapped_column(Float, nullable=False)
    trade_count_ratio: Mapped[float] = mapped_column(Float, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class ModelScoreRecord(Base):
    """Versioned ML anomaly scoring record."""

    __tablename__ = "model_scores"

    __table_args__ = (
        UniqueConstraint(
            "exchange",
            "market_type",
            "symbol",
            "feature_time",
            "model_name",
            "model_version",
            name="uq_model_scores_identity",
        ),
        CheckConstraint(
            "score >= 0 AND score <= 1",
            name="valid_anomaly_score",
        ),
        CheckConstraint(
            "samples_seen > 0",
            name="valid_samples_seen",
        ),
        Index(
            "ix_model_scores_symbol_time",
            "symbol",
            "feature_time",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    market_type: Mapped[str] = mapped_column(String(16), nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)

    feature_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[str] = mapped_column(String(32), nullable=False)
    feature_version: Mapped[str] = mapped_column(String(16), nullable=False)

    score: Mapped[float] = mapped_column(Float, nullable=False)
    samples_seen: Mapped[int] = mapped_column(BigInteger, nullable=False)

    feature_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    model_parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class MarketAlertRecord(Base):
    """Persistent market anomaly alert and investigation record."""

    __tablename__ = "market_alerts"

    __table_args__ = (
        UniqueConstraint(
            "model_score_id",
            name="uq_market_alerts_model_score",
        ),
        CheckConstraint(
            "calibrated_score BETWEEN 0 AND 1",
            name="valid_calibrated_score",
        ),
        CheckConstraint(
            "alert_threshold BETWEEN 0 AND 1",
            name="valid_alert_threshold",
        ),
        CheckConstraint(
            "severity IN ('medium', 'high', 'critical')",
            name="valid_severity",
        ),
        CheckConstraint(
            "status IN ('open', 'acknowledged', 'resolved')",
            name="valid_status",
        ),
        Index(
            "ix_market_alerts_symbol_created_at",
            "symbol",
            "created_at",
        ),
        Index("ix_market_alerts_incident_id", "incident_id"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
        autoincrement=True,
    )

    model_score_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("model_scores.id", ondelete="RESTRICT"),
        nullable=False,
    )

    symbol: Mapped[str] = mapped_column(String(20), nullable=False)

    feature_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    calibrated_score: Mapped[float] = mapped_column(
        Float,
        nullable=False,
    )

    alert_threshold: Mapped[float] = mapped_column(
        Float,
        nullable=False,
    )

    severity: Mapped[str] = mapped_column(
        String(12),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="open",
        server_default="open",
    )

    evidence: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    incident_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("market_incidents.id", ondelete="SET NULL"),
        nullable=True,
    )


class HistoricalKnowledgeChunk(Base):
    """Persisted semantic chunk with an auditable source reference."""

    __tablename__ = "historical_knowledge_chunks"

    __table_args__ = (
        CheckConstraint(
            "source_type IN ('incident', 'document')",
            name="valid_source_type",
        ),
        CheckConstraint(
            "(source_type = 'incident' AND incident_id IS NOT NULL "
            "AND document_path IS NULL AND symbol IS NOT NULL) OR "
            "(source_type = 'document' AND incident_id IS NULL "
            "AND document_path IS NOT NULL AND symbol IS NULL)",
            name="valid_source_reference",
        ),
        UniqueConstraint("source_key", name="uq_historical_knowledge_source_key"),
        Index(
            "ix_historical_knowledge_symbol_source",
            "symbol",
            "source_type",
            "source_timestamp",
        ),
        Index(
            "ix_historical_knowledge_document_path",
            "document_path",
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
        autoincrement=True,
    )
    source_key: Mapped[str] = mapped_column(String(512), nullable=False)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    symbol: Mapped[str | None] = mapped_column(String(20), nullable=True)
    incident_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("market_incidents.id", ondelete="CASCADE"),
        nullable=True,
    )
    document_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    chunk_index: Mapped[int] = mapped_column(BigInteger, nullable=False)
    content: Mapped[str] = mapped_column(String, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(JSONB, nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(128), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class MarketIncidentRecord(Base):
    """Persistent market event episode linked to its contributing alerts."""

    __tablename__ = "market_incidents"

    __table_args__ = (
        UniqueConstraint(
            "exchange",
            "market_type",
            "symbol",
            "start_time",
            name="uq_market_incidents_identity",
        ),
        CheckConstraint(
            "severity IN ('medium', 'high', 'critical')",
            name="valid_severity",
        ),
        CheckConstraint("alert_count > 0", name="valid_alert_count"),
        CheckConstraint(
            "price_range IS NULL OR price_range >= 0",
            name="valid_price_range",
        ),
        Index(
            "ix_market_incidents_symbol_end_time",
            "symbol",
            "end_time",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    market_type: Mapped[str] = mapped_column(String(16), nullable=False)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    start_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    peak_alert_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    peak_calibrated_score: Mapped[float] = mapped_column(Float, nullable=False)
    severity: Mapped[str] = mapped_column(String(12), nullable=False)
    alert_count: Mapped[int] = mapped_column(BigInteger, nullable=False)

    # Aggregated finalized 1-minute candle context over the incident window.
    open: Mapped[Decimal | None] = mapped_column(Numeric(38, 18), nullable=True)
    high: Mapped[Decimal | None] = mapped_column(Numeric(38, 18), nullable=True)
    low: Mapped[Decimal | None] = mapped_column(Numeric(38, 18), nullable=True)
    close: Mapped[Decimal | None] = mapped_column(Numeric(38, 18), nullable=True)
    price_range: Mapped[Decimal | None] = mapped_column(
        Numeric(38, 18), nullable=True
    )
    base_volume: Mapped[Decimal | None] = mapped_column(
        Numeric(38, 18), nullable=True
    )
    quote_volume: Mapped[Decimal | None] = mapped_column(
        Numeric(38, 18), nullable=True
    )
    buy_volume: Mapped[Decimal | None] = mapped_column(
        Numeric(38, 18), nullable=True
    )
    sell_volume: Mapped[Decimal | None] = mapped_column(
        Numeric(38, 18), nullable=True
    )
    trade_count: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    candle_count: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )

    peak_feature_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    detector_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )

    outcome_5m_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome_5m_price: Mapped[Decimal | None] = mapped_column(
        Numeric(38, 18), nullable=True
    )
    outcome_5m_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    outcome_15m_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome_15m_price: Mapped[Decimal | None] = mapped_column(
        Numeric(38, 18), nullable=True
    )
    outcome_15m_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    outcome_1h_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome_1h_price: Mapped[Decimal | None] = mapped_column(
        Numeric(38, 18), nullable=True
    )
    outcome_1h_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ProjectCodeChunk(Base):
    """Versioned source-code chunk with retrieval and Git provenance."""

    __tablename__ = "project_code_chunks"

    __table_args__ = (
        UniqueConstraint("source_key", name="uq_project_code_source_key"),
        Index("ix_project_code_file_symbol", "file_path", "symbol"),
        Index("ix_project_code_embedding_model", "embedding_model"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source_key: Mapped[str] = mapped_column(String(64), nullable=False)
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    symbol: Mapped[str] = mapped_column(String(512), nullable=False)
    language: Mapped[str] = mapped_column(String(32), nullable=False)
    start_line: Mapped[int] = mapped_column(BigInteger, nullable=False)
    end_line: Mapped[int] = mapped_column(BigInteger, nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    content: Mapped[str] = mapped_column(String, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(JSONB, nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(128), nullable=False)
    indexed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AssistantConversation(Base):
    """A private conversation owned by one browser session."""

    __tablename__ = "assistant_conversations"

    __table_args__ = (
        Index(
            "ix_assistant_conversations_owner_updated",
            "owner_session_hash",
            "updated_at",
        ),
    )

    conversation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_session_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False, default="New chat")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class TrendMinute(Base):
    """A finalized BTC spot decision, its causal state and eventual outcomes."""

    __tablename__ = "trend_minutes"
    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    side: Mapped[int]
    z: Mapped[float]
    goal: Mapped[int]
    run: Mapped[int]
    ready: Mapped[bool]
    ended: Mapped[bool]
    replay: Mapped[bool]
    version: Mapped[str | None] = mapped_column(String(64))
    p5: Mapped[float | None]
    p15: Mapped[float | None]
    survived5: Mapped[bool | None]
    survived15: Mapped[bool | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DirectionForecast(Base):
    """Endpoint forecasts are immutable except for delayed verified outcomes."""

    __tablename__ = "direction_forecasts"
    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    version: Mapped[str] = mapped_column(String(64))
    replay: Mapped[bool]
    current_state: Mapped[int]
    probabilities5: Mapped[list[float]] = mapped_column(JSONB)
    probabilities15: Mapped[list[float]] = mapped_column(JSONB)
    actual5: Mapped[int | None]
    actual15: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
