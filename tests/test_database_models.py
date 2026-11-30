from sqlalchemy import UniqueConstraint

from pulserisk.storage.base import Base
from pulserisk.storage.models import RawTrade


def test_raw_trades_table_exists():
    assert "raw_trades" in Base.metadata.tables


def test_raw_trade_has_primary_key():
    table = RawTrade.__table__

    assert table.primary_key.columns.keys() == ["id"]


def test_trade_has_duplicate_prevention_constraint():
    constraints = [
        constraint
        for constraint in RawTrade.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    ]

    assert len(constraints) == 1

    columns = {
        column.name for column in constraints[0].columns
    }

    assert columns == {
        "exchange",
        "market_type",
        "symbol",
        "trade_id",
    }


def test_raw_payload_uses_jsonb():
    column = RawTrade.__table__.columns["raw_payload"]

    assert column.type.__class__.__name__ == "JSONB"


def test_trade_timestamps_are_timezone_aware():
    assert RawTrade.__table__.columns["event_time"].type.timezone
    assert RawTrade.__table__.columns["trade_time"].type.timezone


def test_trade_has_time_series_index():
    indexes = {
        index.name for index in RawTrade.__table__.indexes
    }

    assert "ix_raw_trades_symbol_trade_time" in indexes
