from typing import Literal

AlertSeverity = Literal["medium", "high", "critical"]


def classify_severity(
    calibrated_score: float,
) -> AlertSeverity | None:
    """Classify an anomaly using its calibrated ranking."""

    if not 0.0 <= calibrated_score <= 1.0:
        raise ValueError("Calibrated score must be between 0 and 1.")

    if calibrated_score >= 0.999:
        return "critical"

    if calibrated_score >= 0.995:
        return "high"

    if calibrated_score >= 0.990:
        return "medium"

    return None
