from datetime import UTC, datetime

from pulserisk.detection.incidents import (
    AlertObservation,
    group_alerts_into_incidents,
)
from pulserisk.evaluation.incidents import (
    evaluate_incident_boundaries,
    evaluate_incident_grouping,
    validate_evidence_package_integrity,
    validate_incident_integrity,
)


def test_synthetic_incident_grouping_fixture_matches_exact_groups():
    data = [
        {
            "alert_id": 1,
            "symbol": "BTCUSDT",
            "feature_time": "2026-01-01T00:00:00+00:00",
            "calibrated_score": 0.991,
            "severity": "critical",
        },
        {
            "alert_id": 2,
            "symbol": "BTCUSDT",
            "feature_time": "2026-01-01T00:02:00+00:00",
            "calibrated_score": 0.992,
            "severity": "critical",
        },
        {
            "alert_id": 3,
            "symbol": "ETHUSDT",
            "feature_time": "2026-01-01T00:00:00+00:00",
            "calibrated_score": 0.993,
            "severity": "high",
        },
    ]
    result = evaluate_incident_grouping(data, expected_groups=[[1, 2], [3]])
    assert result["synthetic_exact_group_match"] is True
    assert result["synthetic_fixture_evaluation"] is True


def test_integrity_checker_flags_future_and_unresolved_evidence():
    result = validate_incident_integrity(
        incidents=[{
            "id": 5,
            "symbol": "BTCUSDT",
            "start_time": "2026-01-01T00:00:00+00:00",
            "end_time": "2026-01-01T00:05:00+00:00",
            "alert_ids": [10],
        }],
        alerts=[{
            "id": 10,
            "incident_id": 5,
            "symbol": "BTCUSDT",
            "feature_time": "2026-01-01T00:01:00+00:00",
            "model_score_id": 100,
        }],
        scores=[],
        evidence=[{
            "source_ref": "candle:200",
            "incident_id": 5,
            "symbol": "BTCUSDT",
            "timestamp": "2026-01-01T00:06:00+00:00",
        }],
        as_of=datetime(2026, 1, 1, 0, 5, tzinfo=UTC),
    )
    assert result["valid"] is False
    assert {item["code"] for item in result["errors"]} == {
        "missing_score",
        "evidence_outside_incident_window",
        "future_evidence",
    }


def test_evidence_package_integrity_resolves_refs_and_matches_sql_aggregates():
    timestamp = "2026-01-01T00:02:00+00:00"
    result = validate_evidence_package_integrity(
        requested_symbol="BTCUSDT",
        start_time=datetime.fromisoformat("2026-01-01T00:00:00+00:00"),
        end_time=datetime.fromisoformat("2026-01-01T00:05:00+00:00"),
        as_of=datetime.fromisoformat("2026-01-01T00:05:00+00:00"),
        source_registry=[{
            "source_ref": "candle:100",
            "source_type": "candle",
            "record_id": 100,
            "symbol": "BTCUSDT",
            "timestamp": timestamp,
        }],
        underlying_records=[{
            "source_type": "candle",
            "record_id": 100,
            "symbol": "BTCUSDT",
            "timestamp": timestamp,
        }],
        facts=[{
            "label": "close price",
            "value": 65010,
            "source_refs": ["candle:100"],
        }],
        observed_aggregates={"candle_count": 5, "base_volume": 12.5},
        independent_sql_aggregates={"candle_count": 5, "base_volume": 12.5},
    )

    assert result["valid"] is True
    assert result["error_count"] == 0
    assert result["resolved_source_count"] == 1


def test_evidence_package_integrity_flags_mismatches_and_future_records():
    result = validate_evidence_package_integrity(
        requested_symbol="BTCUSDT",
        start_time=datetime.fromisoformat("2026-01-01T00:00:00+00:00"),
        end_time=datetime.fromisoformat("2026-01-01T00:05:00+00:00"),
        as_of=datetime.fromisoformat("2026-01-01T00:05:00+00:00"),
        source_registry=[{
            "source_ref": "trade:9",
            "source_type": "trade",
            "record_id": 9,
            "symbol": "ETHUSDT",
            "timestamp": "2026-01-01T00:06:00+00:00",
        }],
        underlying_records=[{
            "source_type": "trade",
            "record_id": 9,
            "symbol": "ETHUSDT",
            "timestamp": "2026-01-01T00:07:00+00:00",
        }],
        facts=[{"label": "fact", "value": "x", "source_refs": ["trade:missing"]}],
        observed_aggregates={"buy_volume": 10.0},
        independent_sql_aggregates={"buy_volume": 9.5},
    )

    codes = {item["code"] for item in result["errors"]}
    assert result["valid"] is False
    assert {
        "source_symbol_mismatch",
        "underlying_record_symbol_mismatch",
        "evidence_timestamp_mismatch",
        "evidence_outside_requested_window",
        "future_evidence",
        "fact_source_reference_unresolved",
        "aggregate_value_mismatch",
    }.issubset(codes)


def test_incident_boundary_duration_and_severity_match_synthetic_labels():
    start = datetime.fromisoformat("2026-01-01T00:00:00+00:00")
    observations = [
        AlertObservation(1, "BTCUSDT", start, 0.991, "critical"),
        AlertObservation(2, "BTCUSDT", start.replace(minute=2), 0.995, "high"),
    ]
    episodes = group_alerts_into_incidents(observations)
    result = evaluate_incident_boundaries(
        episodes,
        [{
            "symbol": "BTCUSDT",
            "start_time": "2026-01-01T00:00:00+00:00",
            "end_time": "2026-01-01T00:02:00+00:00",
            "severity": "critical",
            "alert_ids": [1, 2],
        }],
    )
    assert result["exact_boundary_match"] is True
    assert result["actual_episodes"][0]["duration_seconds"] == 120
