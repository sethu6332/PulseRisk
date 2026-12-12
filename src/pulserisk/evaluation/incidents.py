"""Synthetic incident grouping checks and evidence-integrity validators."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pulserisk.detection.incidents import (
    AlertObservation,
    group_alerts_into_incidents,
)


def evaluate_incident_grouping(
    alerts: list[dict[str, Any]],
    *,
    expected_groups: list[list[int]] | None = None,
    max_gap_seconds: int = 300,
) -> dict[str, Any]:
    """Evaluate deterministic group membership; synthetic results stay synthetic."""
    from datetime import timedelta

    observations = [
        AlertObservation(
            alert_id=int(item["alert_id"]),
            symbol=str(item["symbol"]),
            feature_time=datetime.fromisoformat(item["feature_time"]),
            calibrated_score=float(item["calibrated_score"]),
            severity=item["severity"],
        )
        for item in alerts
    ]
    episodes = group_alerts_into_incidents(
        observations,
        max_gap=timedelta(seconds=max_gap_seconds),
    )
    actual = [sorted(item.alert_ids) for item in episodes]
    result: dict[str, Any] = {
        "episode_count": len(episodes),
        "alert_count": len(observations),
        "actual_groups": actual,
        "synthetic_fixture_evaluation": expected_groups is not None,
        "synthetic_exact_group_match": None,
    }
    if expected_groups is not None:
        expected = sorted(sorted(group) for group in expected_groups)
        result["synthetic_exact_group_match"] = sorted(actual) == expected
        result["warning"] = (
            "Synthetic grouping fixture agreement is not production incident accuracy."
        )
    return result


def validate_incident_integrity(
    *,
    incidents: list[dict[str, Any]],
    alerts: list[dict[str, Any]],
    scores: list[dict[str, Any]],
    evidence: list[dict[str, Any]],
    as_of: datetime,
) -> dict[str, Any]:
    """Validate references, symbol/time scope and as-of constraints on supplied rows."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware.")
    alert_by_id = {int(row["id"]): row for row in alerts}
    score_by_id = {int(row["id"]): row for row in scores}
    incident_ids = {int(row["id"]) for row in incidents}
    errors: list[dict[str, Any]] = []

    for incident in incidents:
        start = datetime.fromisoformat(incident["start_time"])
        end = datetime.fromisoformat(incident["end_time"])
        for alert_id in incident.get("alert_ids", []):
            alert = alert_by_id.get(int(alert_id))
            if alert is None:
                errors.append({
                    "code": "missing_alert",
                    "incident_id": incident["id"],
                    "alert_id": alert_id,
                })
                continue
            if alert.get("incident_id") not in (None, incident["id"]):
                errors.append({
                    "code": "wrong_incident_link",
                    "incident_id": incident["id"],
                    "alert_id": alert_id,
                })
            if alert.get("symbol") != incident.get("symbol"):
                errors.append({
                    "code": "alert_symbol_mismatch",
                    "incident_id": incident["id"],
                    "alert_id": alert_id,
                })
            alert_time = datetime.fromisoformat(alert["feature_time"])
            if not start <= alert_time <= end:
                errors.append({
                    "code": "alert_outside_incident_window",
                    "incident_id": incident["id"],
                    "alert_id": alert_id,
                })
            if int(alert["model_score_id"]) not in score_by_id:
                errors.append({
                    "code": "missing_score",
                    "alert_id": alert_id,
                    "score_id": alert["model_score_id"],
                })

    for row in alerts:
        incident_id = row.get("incident_id")
        if incident_id is not None and int(incident_id) not in incident_ids:
            errors.append({
                "code": "orphan_incident_reference",
                "alert_id": row["id"],
                "incident_id": incident_id,
            })

    for item in evidence:
        timestamp = datetime.fromisoformat(item["timestamp"])
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            errors.append({
                "code": "naive_evidence_timestamp",
                "source_ref": item.get("source_ref"),
            })
            continue
        if timestamp > as_of:
            errors.append({
                "code": "future_evidence",
                "source_ref": item.get("source_ref"),
            })
        incident = next(
            (row for row in incidents if row.get("id") == item.get("incident_id")),
            None,
        )
        if incident is not None:
            if item.get("symbol") != incident.get("symbol"):
                errors.append({
                    "code": "evidence_symbol_mismatch",
                    "source_ref": item.get("source_ref"),
                })
            start = datetime.fromisoformat(incident["start_time"])
            end = datetime.fromisoformat(incident["end_time"])
            if not start <= timestamp <= end:
                errors.append({
                    "code": "evidence_outside_incident_window",
                    "source_ref": item.get("source_ref"),
                })

    return {
        "valid": not errors,
        "error_count": len(errors),
        "errors": errors,
    }
