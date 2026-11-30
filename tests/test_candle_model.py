from pulserisk.storage.base import Base
from pulserisk.storage.models import Candle


def test_candles_table_exists():
    assert "candles" in Base.metadata.tables


def test_candle_supported_intervals():
    constraints = [
        str(constraint.sqltext)
        for constraint in Candle.__table__.constraints
        if getattr(constraint, "name", None) == "ck_candles_valid_interval"
    ]

    assert len(constraints) == 1

    for interval in ("1m", "5m", "15m", "1h"):
        assert interval in constraints[0]


def test_candle_has_ohlcv_columns():
    expected = {
        "open", "high", "low", "close",
        "volume", "quote_volume",
        "buy_volume", "sell_volume",
    }

    assert expected.issubset(Candle.__table__.columns.keys())


def test_candle_has_finalization_status():
    assert "is_finalized" in Candle.__table__.columns


def test_candle_unique_constraint_exists():
    constraints = [
        constraint
        for constraint in Candle.__table__.constraints
        if getattr(constraint, "name", None)
        == "uq_candles_market_interval_open_time"
    ]

    assert len(constraints) == 1


def test_candle_has_time_series_index():
    indexes = {index.name for index in Candle.__table__.indexes}

    assert "ix_candles_symbol_interval_open_time" in indexes
