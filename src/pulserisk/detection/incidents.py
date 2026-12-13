"""Deterministic grouping of related market alerts into incident episodes."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from typing import Literal

AlertSeverity = Literal["medium", "high", "critical"]

DEFAULT_MAX_INTER_ALERT_GAP = timedelta(minutes=5)

SEVERITY_RANK = {
    "medium": 1,
    "high": 2,
    "critical": 3,
}


@dataclass(frozen=True, slots=True)
class AlertObservation:
    """Minimum calibrated alert information needed for grouping."""

    alert_id: int
    symbol: str
    feature_time: datetime
    calibrated_score: float
    severity: AlertSeverity

    def __post_init__(self) -> None:
        if (
            isinstance(self.alert_id, bool)
            or not isinstance(self.alert_id, int)
            or self.alert_id <= 0
        ):
            raise ValueError("Alert ID must be a positive integer.")

        if not isinstance(self.symbol, str) or not self.symbol.strip():
            raise ValueError("Alert symbol cannot be empty.")

        object.__setattr__(self, "symbol", self.symbol.strip().upper())

        if not isinstance(self.feature_time, datetime):
            raise ValueError("Feature time must be a datetime.")

        if (
            self.feature_time.tzinfo is None
            or self.feature_time.utcoffset() is None
        ):
            raise ValueError("Feature time must be timezone-aware.")

        score = float(self.calibrated_score)

        if not isfinite(score) or not 0.0 <= score <= 1.0:
            raise ValueError("Calibrated score must be finite and between 0 and 1.")

        object.__setattr__(self, "calibrated_score", score)

        if self.severity not in SEVERITY_RANK:
            raise ValueError("Invalid alert severity.")


@dataclass(frozen=True, slots=True)
class IncidentEpisode:
    """Summary of alerts grouped into one market episode."""

    symbol: str
    start_time: datetime
    end_time: datetime
    peak_alert_id: int
    peak_calibrated_score: float
    severity: AlertSeverity
    alert_count: int
    alert_ids: tuple[int, ...]


def _summarize_group(
    alerts: list[AlertObservation],
) -> IncidentEpisode:
    peak_alert = max(alerts, key=lambda item: item.calibrated_score)

    worst_severity = max(
        (item.severity for item in alerts),
        key=SEVERITY_RANK.__getitem__,
    )

    return IncidentEpisode(
        symbol=alerts[0].symbol,
        start_time=alerts[0].feature_time,
        end_time=alerts[-1].feature_time,
        peak_alert_id=peak_alert.alert_id,
        peak_calibrated_score=peak_alert.calibrated_score,
        severity=worst_severity,
        alert_count=len(alerts),
        alert_ids=tuple(item.alert_id for item in alerts),
    )


def group_alerts_into_incidents(
    alerts: Iterable[AlertObservation],
    *,
    max_gap: timedelta = DEFAULT_MAX_INTER_ALERT_GAP,
) -> list[IncidentEpisode]:
    """Group same-symbol alerts separated by no more than max_gap.

    This is an episode-grouping heuristic, not a causal or manipulation
    detector. The caller controls the input alert set and transaction.
    """

    if not isinstance(max_gap, timedelta):
        raise TypeError("Maximum alert gap must be a timedelta.")

    if max_gap < timedelta(0):
        raise ValueError("Maximum alert gap cannot be negative.")

    observations = list(alerts)
    seen_ids: set[int] = set()

    for observation in observations:
        if not isinstance(observation, AlertObservation):
            raise TypeError("All inputs must be AlertObservation instances.")

        if observation.alert_id in seen_ids:
            raise ValueError(f"Duplicate alert ID: {observation.alert_id}")

        seen_ids.add(observation.alert_id)

    observations.sort(
        key=lambda item: (
            item.symbol,
            item.feature_time,
            item.alert_id,
        )
    )

    groups: list[list[AlertObservation]] = []
    current_group: list[AlertObservation] = []

    for observation in observations:
        if not current_group:
            current_group.append(observation)
            continue

        previous = current_group[-1]
        same_episode = (
            observation.symbol == previous.symbol
            and observation.feature_time - previous.feature_time <= max_gap
        )

        if same_episode:
            current_group.append(observation)
        else:
            groups.append(current_group)
            current_group = [observation]

    if current_group:
        groups.append(current_group)

    episodes = [_summarize_group(group) for group in groups]

    return sorted(
        episodes,
        key=lambda item: (item.start_time, item.symbol),
    )
