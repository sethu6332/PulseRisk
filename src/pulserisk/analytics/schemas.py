"""Typed response contracts for PostgreSQL-backed market analytics."""

from datetime import datetime

from pydantic import BaseModel


class AnalyticsSampleCounts(BaseModel):
    candles: int
    features: int
    model_scores: int
    alerts: int
    incidents: int


class MarketAnalyticsSummary(BaseModel):
    symbol: str
    start_time: datetime
    end_time: datetime
    sample_counts: AnalyticsSampleCounts
    price_action_sample_count: int
    first_candle_id: int | None
    first_candle_time: datetime | None
    open: float | None
    last_candle_id: int | None
    last_candle_time: datetime | None
    close: float | None
    high: float | None
    high_candle_id: int | None
    high_time: datetime | None
    low: float | None
    low_candle_id: int | None
    low_time: datetime | None
    price_range: float | None
    return_pct: float | None
    range_pct: float | None
    max_drawdown_pct: float | None
    max_drawdown_candle_id: int | None
    max_drawdown_time: datetime | None
    max_swing_pct: float | None
    max_swing_candle_id: int | None
    max_swing_time: datetime | None
    base_volume: float | None
    quote_volume: float | None
    trade_count: int | None
    source_candle_ids: list[int]
    source_candle_ids_truncated: bool


class AnalyticsPeak(BaseModel):
    metric: str
    source_table: str
    source_record_id: int | None
    timestamp: datetime | None
    value: float | None
    sample_count: int


class IncidentRanking(BaseModel):
    rank: int
    incident_id: int
    symbol: str
    start_time: datetime
    end_time: datetime
    severity: str
    value: float


class MarketAnalyticsPeaks(BaseModel):
    symbol: str
    start_time: datetime
    end_time: datetime
    incident_sample_count: int
    ranking_limit: int
    feature_peaks: list[AnalyticsPeak]
    raw_score_peak: AnalyticsPeak
    calibrated_alert_peak: AnalyticsPeak
    incident_rankings: dict[str, list[IncidentRanking]]


class IncidentOutcomeStatistics(BaseModel):
    severity: str
    horizon: str
    sample_count: int
    average_return: float | None
    median_return: float | None
    minimum_return: float | None
    maximum_return: float | None
    source_incident_ids: list[int]
    source_record_ids_truncated: bool


class MarketIncidentOutcomeAnalytics(BaseModel):
    symbol: str
    start_time: datetime
    end_time: datetime
    as_of: datetime
    severity_filter: str | None
    groups: list[IncidentOutcomeStatistics]
