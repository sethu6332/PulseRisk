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


def test_market_features_table_exists():
    assert "market_features" in Base.metadata.tables


def test_market_features_unique_constraint():
    table = Base.metadata.tables["market_features"]

    constraints = [
        c for c in table.constraints
        if getattr(c, "name", None) == "uq_market_features_identity"
    ]

    assert len(constraints) == 1


def test_market_features_has_all_features():
    table = Base.metadata.tables["market_features"]

    expected = {
        "log_return_1m",
        "volatility_5m",
        "volatility_15m",
        "volatility_1h",
        "return_1h",
        "relative_volume_1m",
        "volume_imbalance_1m",
        "trade_count_ratio",
    }

    assert expected.issubset(table.columns.keys())


def test_market_features_has_version():
    assert "feature_version" in Base.metadata.tables["market_features"].columns


def test_model_scores_table_exists():
    assert "model_scores" in Base.metadata.tables


def test_model_scores_unique_constraint():
    table = Base.metadata.tables["model_scores"]

    constraints = [
        c for c in table.constraints
        if getattr(c, "name", None) == "uq_model_scores_identity"
    ]

    assert len(constraints) == 1


def test_model_score_has_feature_snapshot():
    table = Base.metadata.tables["model_scores"]

    assert "feature_snapshot" in table.columns
    assert "model_parameters" in table.columns


def test_model_score_has_version_information():
    table = Base.metadata.tables["model_scores"]

    assert "model_version" in table.columns
    assert "feature_version" in table.columns
