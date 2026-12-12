"""Synthetic incident grouping checks and evidence-integrity validators."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pulserisk.detection.incidents import (
    AlertObservation,
    group_alerts_into_incidents,
)


def evaluate_incident_grouping(
    alerts: list[dict[str, Any]],
    *,
    expected_groups: list[list[int]] | None = None,
    expected_episodes: list[dict[str, Any]] | None = None,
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
    if expected_episodes is not None:
        result["synthetic_boundary_evaluation"] = evaluate_incident_boundaries(
            episodes,
            expected_episodes,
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


def validate_evidence_package_integrity(
    *,
    requested_symbol: str,
    start_time: datetime,
    end_time: datetime,
    as_of: datetime,
    source_registry: list[dict[str, Any]],
    underlying_records: list[dict[str, Any]],
    facts: list[dict[str, Any]],
    observed_aggregates: dict[str, Any],
    independent_sql_aggregates: dict[str, Any],
) -> dict[str, Any]:
    """Check evidence references and copied facts against supplied SQL rows.

    The caller supplies the rows retrieved from the source tables and the
    independently calculated aggregate query result. This helper validates
    their traceability; it does not manufacture or query market data itself.
    """
    from math import isclose

    for name, value in (
        ("start_time", start_time),
        ("end_time", end_time),
        ("as_of", as_of),
    ):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must be timezone-aware.")
    start_utc = start_time.astimezone(UTC)
    end_utc = end_time.astimezone(UTC)
    as_of_utc = as_of.astimezone(UTC)
    if start_utc > end_utc:
        raise ValueError("start_time must not be after end_time.")

    errors: list[dict[str, Any]] = []
    registry_by_ref: dict[str, dict[str, Any]] = {}
    for item in source_registry:
        source_ref = str(item.get("source_ref", ""))
        if not source_ref:
            errors.append({"code": "missing_source_ref"})
            continue
        if source_ref in registry_by_ref:
            errors.append({"code": "duplicate_source_ref", "source_ref": source_ref})
            continue
        registry_by_ref[source_ref] = item

    record_by_identity: dict[tuple[str, str], dict[str, Any]] = {}
    for record in underlying_records:
        identity = (
            str(record.get("source_type", "")),
            str(record.get("record_id", "")),
        )
        if identity in record_by_identity:
            errors.append({
                "code": "duplicate_underlying_record",
                "source_type": identity[0],
                "record_id": identity[1],
            })
            continue
        record_by_identity[identity] = record

    requested_symbol = requested_symbol.strip().upper()
    for source_ref, entry in registry_by_ref.items():
        source_type = str(entry.get("source_type", ""))
        record_id = entry.get("record_id")
        if record_id is None:
            continue
        record = record_by_identity.get((source_type, str(record_id)))
        if record is None:
            errors.append({
                "code": "unresolved_source_reference",
                "source_ref": source_ref,
            })
            continue

        if str(entry.get("symbol", "")).upper() != requested_symbol:
            errors.append({
                "code": "source_symbol_mismatch",
                "source_ref": source_ref,
            })
        if str(record.get("symbol", "")).upper() != requested_symbol:
            errors.append({
                "code": "underlying_record_symbol_mismatch",
                "source_ref": source_ref,
            })

        try:
            registry_time = datetime.fromisoformat(str(entry["timestamp"]))
            record_time = datetime.fromisoformat(str(record["timestamp"]))
        except (KeyError, TypeError, ValueError):
            errors.append({
                "code": "invalid_evidence_timestamp",
                "source_ref": source_ref,
            })
            continue
        if (
            registry_time.tzinfo is None
            or registry_time.utcoffset() is None
            or record_time.tzinfo is None
            or record_time.utcoffset() is None
        ):
            errors.append({
                "code": "naive_evidence_timestamp",
                "source_ref": source_ref,
            })
            continue
        registry_utc = registry_time.astimezone(UTC)
        record_utc = record_time.astimezone(UTC)
        if registry_utc != record_utc:
            errors.append({
                "code": "evidence_timestamp_mismatch",
                "source_ref": source_ref,
            })
        if not start_utc <= record_utc <= end_utc:
            errors.append({
                "code": "evidence_outside_requested_window",
                "source_ref": source_ref,
            })
        if record_utc > as_of_utc:
            errors.append({
                "code": "future_evidence",
                "source_ref": source_ref,
            })

    for fact in facts:
        refs = fact.get("source_refs", [])
        if not refs:
            errors.append({"code": "fact_missing_source_refs"})
        for source_ref in refs:
            if source_ref not in registry_by_ref:
                errors.append({
                    "code": "fact_source_reference_unresolved",
                    "source_ref": source_ref,
                })

    aggregate_keys = set(observed_aggregates)
    expected_keys = set(independent_sql_aggregates)
    if aggregate_keys != expected_keys:
        errors.append({
            "code": "aggregate_field_mismatch",
            "observed_fields": sorted(aggregate_keys),
            "expected_fields": sorted(expected_keys),
        })
    for name in sorted(aggregate_keys & expected_keys):
        observed = observed_aggregates[name]
        expected = independent_sql_aggregates[name]
        matches = observed == expected
        if (
            isinstance(observed, (int, float))
            and not isinstance(observed, bool)
            and isinstance(expected, (int, float))
            and not isinstance(expected, bool)
        ):
            matches = isclose(
                float(observed),
                float(expected),
                rel_tol=1e-9,
                abs_tol=1e-9,
            )
        if not matches:
            errors.append({
                "code": "aggregate_value_mismatch",
                "field": name,
            })

    return {
        "valid": not errors,
        "error_count": len(errors),
        "errors": errors,
        "resolved_source_count": len(registry_by_ref),
        "underlying_record_count": len(record_by_identity),
        "fact_count": len(facts),
    }


def evaluate_incident_boundaries(
    episodes: list[Any],
    expected_episodes: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compare episode boundaries, duration, severity and alert IDs to labels."""
    actual = [
        {
            "symbol": episode.symbol,
            "start_time": episode.start_time.astimezone(UTC).isoformat(),
            "end_time": episode.end_time.astimezone(UTC).isoformat(),
            "duration_seconds": (
                episode.end_time - episode.start_time
            ).total_seconds(),
            "severity": episode.severity,
            "alert_ids": sorted(episode.alert_ids),
        }
        for episode in episodes
    ]
    expected = [
        {
            "symbol": str(item["symbol"]).upper(),
            "start_time": datetime.fromisoformat(
                item["start_time"]
            ).astimezone(UTC).isoformat(),
            "end_time": datetime.fromisoformat(
                item["end_time"]
            ).astimezone(UTC).isoformat(),
            "duration_seconds": (
                datetime.fromisoformat(item["end_time"])
                - datetime.fromisoformat(item["start_time"])
            ).total_seconds(),
            "severity": item["severity"],
            "alert_ids": sorted(item["alert_ids"]),
        }
        for item in expected_episodes
    ]
    matches = sorted(actual, key=lambda item: item["start_time"]) == sorted(
        expected,
        key=lambda item: item["start_time"],
    )
    return {
        "episode_count": len(actual),
        "expected_episode_count": len(expected),
        "exact_boundary_match": matches,
        "actual_episodes": actual,
        "status": "passed" if matches else "failed",
    }
