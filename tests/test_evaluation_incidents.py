from datetime import UTC, datetime

from pulserisk.evaluation.incidents import (
    evaluate_incident_grouping,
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
