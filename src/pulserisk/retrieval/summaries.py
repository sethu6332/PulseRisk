"""Deterministic text summaries for persisted market incidents."""

import datetime
import typing


_FEATURE_KEYS = (
    "volatility_5m",
    "volatility_15m",
    "volatility_1h",
    "relative_volume_1m",
    "volume_imbalance_1m",
    "trade_count_ratio",
    "log_return_1m",
    "return_1h",
)


def _number(value: typing.Any) -> str:
    """Format a persisted numeric value consistently for text indexing."""
    return format(float(value), ".8g")


def _timestamp(value: datetime.datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Incident timestamps must be timezone-aware.")
    return value.astimezone(datetime.UTC).isoformat(timespec="seconds")


def build_incident_summary(
    incident: typing.Any,
    *,
    as_of: datetime.datetime | None = None,
) -> str:
    """Build a concise summary using persisted values only.

    No candles, prices, percentages, or elapsed outcomes are recalculated here.
    """
    timestamp = as_of or datetime.datetime.now(datetime.UTC)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("Summary as_of timestamp must be timezone-aware.")

    feature_snapshot = incident.peak_feature_snapshot or {}
    feature_values = []
    for key in _FEATURE_KEYS:
        value = feature_snapshot.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            feature_values.append((key, float(value)))
    feature_values.sort(key=lambda item: (-abs(item[1]), item[0]))
    feature_text = (
        ", ".join(f"{key}={_number(value)}" for key, value in feature_values[:5])
        if feature_values
        else "not available in the persisted peak feature snapshot"
    )

    volume_fields = (
        ("base volume", incident.base_volume),
        ("quote volume", incident.quote_volume),
        ("buy volume", incident.buy_volume),
        ("sell volume", incident.sell_volume),
        ("trade count", incident.trade_count),
    )
    volume_text = ", ".join(
        f"{name}={_number(value)}"
        for name, value in volume_fields
        if value is not None
    )
    if not volume_text:
        volume_text = "not available in persisted incident context"

    outcomes = []
    for horizon in ("5m", "15m", "1h"):
        outcome_return = getattr(incident, f"outcome_{horizon}_return")
        outcome_price = getattr(incident, f"outcome_{horizon}_price")
        outcome_time = getattr(incident, f"outcome_{horizon}_time")
        if (
            outcome_return is not None
            and outcome_time is not None
            and outcome_time <= timestamp
        ):
            details = f"{horizon} return={_number(outcome_return)}"
            if outcome_price is not None:
                details += f", price={_number(outcome_price)}"
            details += f", outcome_time={_timestamp(outcome_time)}"
            outcomes.append(details)

    outcome_text = (
        "; ".join(outcomes)
        if outcomes
        else "no elapsed post-incident outcomes persisted"
    )

    metadata = incident.detector_metadata or {}
    detector = metadata.get("model_name")
    if detector:
        detector_text = (
            f"Detector: {detector}; model_version="
            f"{metadata.get('model_version', 'unknown')}."
        )
    else:
        detector_text = "Detector metadata unavailable."

    return " ".join(
        (
            f"Incident {incident.id} for {incident.symbol}.",
            f"Episode: {_timestamp(incident.start_time)} to "
            f"{_timestamp(incident.end_time)} UTC.",
            f"Severity: {incident.severity}; alert_count={incident.alert_count}; "
            f"peak_alert_id={incident.peak_alert_id}; "
            f"peak_calibrated_score={_number(incident.peak_calibrated_score)}.",
            f"Dominant persisted feature drivers: {feature_text}.",
            f"Persisted volume and order-flow context: {volume_text}.",
            f"Elapsed post-incident outcomes: {outcome_text}.",
            detector_text,
        )
    )
