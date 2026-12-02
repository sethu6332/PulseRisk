from math import isfinite
from typing import Any

from pulserisk.features.market_features import MarketFeatures


def build_investigation_evidence(
    features: MarketFeatures,
    *,
    raw_score: float,
    calibrated_score: float,
    alert_threshold: float,
) -> dict[str, Any]:
    """Build a descriptive, reproducible market investigation snapshot."""

    values = {
        name: float(getattr(features, name))
        for name in (
            "log_return_1m",
            "volatility_5m",
            "volatility_15m",
            "volatility_1h",
            "return_1h",
            "relative_volume_1m",
            "volume_imbalance_1m",
            "trade_count_ratio",
        )
    }

    numeric_values = [
        raw_score,
        calibrated_score,
        alert_threshold,
        *values.values(),
    ]

    if not all(isfinite(float(value)) for value in numeric_values):
        raise ValueError("Investigation inputs must be finite.")

    if not 0 <= raw_score <= 1:
        raise ValueError("Raw score must be between 0 and 1.")

    if not 0 <= calibrated_score <= 1:
        raise ValueError("Calibrated score must be between 0 and 1.")

    if not 0 <= alert_threshold <= 1:
        raise ValueError("Alert threshold must be between 0 and 1.")

    if values["relative_volume_1m"] < 0:
        raise ValueError("Relative volume cannot be negative.")

    if values["trade_count_ratio"] < 0:
        raise ValueError("Trade count ratio cannot be negative.")

    if not -1 <= values["volume_imbalance_1m"] <= 1:
        raise ValueError("Volume imbalance must be between -1 and 1.")

    log_return = values["log_return_1m"]
    imbalance = values["volume_imbalance_1m"]

    direction = "up" if log_return > 0 else "down" if log_return < 0 else "flat"

    volume_state = (
        "above_baseline"
        if values["relative_volume_1m"] > 1
        else "below_baseline"
        if values["relative_volume_1m"] < 1
        else "at_baseline"
    )

    trade_activity = (
        "above_baseline"
        if values["trade_count_ratio"] > 1
        else "below_baseline"
        if values["trade_count_ratio"] < 1
        else "at_baseline"
    )

    order_flow = (
        "buyer_initiated_volume_dominant"
        if imbalance > 0
        else "seller_initiated_volume_dominant"
        if imbalance < 0
        else "balanced_or_zero"
    )

    observations = [
        f"One-minute price return direction: {direction}.",
        (
            f"One-minute volume is "
            f"{values['relative_volume_1m']:.2f}x its trailing baseline."
        ),
        (
            f"One-minute trade count is "
            f"{values['trade_count_ratio']:.2f}x its trailing baseline."
        ),
        f"Volume imbalance: {order_flow}.",
        (f"One-hour price return: {values['return_1h'] * 100:.4f}%."),
    ]

    return {
        "schema_version": "1.0",
        "source": "pulserisk_market_features",
        "symbol": features.symbol,
        "feature_version": features.feature_version,
        "model": {
            "raw_score": float(raw_score),
            "calibrated_score": float(calibrated_score),
            "alert_threshold": float(alert_threshold),
        },
        "market_context": {
            **values,
            "one_minute_direction": direction,
            "volume_state": volume_state,
            "trade_activity": trade_activity,
            "order_flow": order_flow,
        },
        "observations": observations,
        "limitations": (
            "These are descriptive observations from market features. "
            "They do not establish causation or predict future price movement."
        ),
    }
