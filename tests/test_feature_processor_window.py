from datetime import UTC, datetime, timedelta

from pulserisk.features.processor import _has_consecutive_minute_timestamps


def test_consecutive_minute_timestamps_accepts_exact_one_minute_steps():
    start = datetime(2026, 12, 12, tzinfo=UTC)
    timestamps = [start + timedelta(minutes=index) for index in range(61)]

    assert _has_consecutive_minute_timestamps(timestamps)


def test_consecutive_minute_timestamps_rejects_missing_minute():
    start = datetime(2026, 12, 12, tzinfo=UTC)
    timestamps = [
        start + timedelta(minutes=index)
        for index in range(62)
        if index != 20
    ]

    assert not _has_consecutive_minute_timestamps(timestamps)


def test_consecutive_minute_timestamps_rejects_misaligned_step():
    start = datetime(2026, 12, 12, tzinfo=UTC)
    timestamps = [
        start,
        start + timedelta(minutes=1, seconds=1),
        start + timedelta(minutes=2),
    ]

    assert not _has_consecutive_minute_timestamps(timestamps)
