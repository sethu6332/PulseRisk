from datetime import UTC, datetime, timedelta

import pytest

from pulserisk.detection.incidents import (
    AlertObservation,
    group_alerts_into_incidents,
)

BASE_TIME = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def make_alert(
    alert_id,
    minutes,
    *,
    symbol="BTCUSDT",
    score=0.995,
    severity="medium",
):
    return AlertObservation(
        alert_id=alert_id,
        symbol=symbol,
        feature_time=BASE_TIME + timedelta(minutes=minutes),
        calibrated_score=score,
        severity=severity,
    )


def test_related_alerts_form_one_episode():
    alerts = [
        make_alert(3, 7, score=0.999, severity="high"),
        make_alert(1, 0, score=0.991, severity="medium"),
        make_alert(2, 3, score=0.996, severity="critical"),
    ]

    episodes = group_alerts_into_incidents(alerts)

    assert len(episodes) == 1

    episode = episodes[0]
    assert episode.symbol == "BTCUSDT"
    assert episode.start_time == BASE_TIME
    assert episode.end_time == BASE_TIME + timedelta(minutes=7)
    assert episode.alert_count == 3
    assert episode.alert_ids == (1, 2, 3)
    assert episode.peak_alert_id == 3
    assert episode.peak_calibrated_score == 0.999
    assert episode.severity == "critical"


def test_gap_greater_than_five_minutes_starts_new_episode():
    alerts = [
        make_alert(1, 0),
        make_alert(2, 5),
        make_alert(3, 11),
    ]

    episodes = group_alerts_into_incidents(alerts)

    assert len(episodes) == 2
    assert episodes[0].alert_ids == (1, 2)
    assert episodes[1].alert_ids == (3,)


def test_alerts_from_different_symbols_never_merge():
    alerts = [
        make_alert(1, 0, symbol="BTCUSDT"),
        make_alert(2, 1, symbol="ETHUSDT"),
    ]

    episodes = group_alerts_into_incidents(alerts)

    assert len(episodes) == 2
    assert {episode.symbol for episode in episodes} == {"BTCUSDT", "ETHUSDT"}


def test_empty_alert_list_returns_no_episodes():
    assert group_alerts_into_incidents([]) == []


def test_custom_gap_is_respected():
    alerts = [
        make_alert(1, 0),
        make_alert(2, 10),
    ]

    episodes = group_alerts_into_incidents(
        alerts,
        max_gap=timedelta(minutes=10),
    )

    assert len(episodes) == 1


def test_negative_gap_is_rejected():
    with pytest.raises(ValueError, match="cannot be negative"):
        group_alerts_into_incidents(
            [],
            max_gap=timedelta(minutes=-1),
        )


def test_duplicate_alert_ids_are_rejected():
    alerts = [
        make_alert(1, 0),
        make_alert(1, 1),
    ]

    with pytest.raises(ValueError, match="Duplicate alert ID"):
        group_alerts_into_incidents(alerts)


def test_naive_timestamp_is_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        AlertObservation(
            alert_id=1,
            symbol="BTCUSDT",
            feature_time=datetime(2026, 12, 1, 10, 0),
            calibrated_score=0.995,
            severity="medium",
        )


def test_invalid_calibrated_score_is_rejected():
    with pytest.raises(ValueError, match="Calibrated score"):
        make_alert(1, 0, score=1.5)
