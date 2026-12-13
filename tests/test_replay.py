from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from pulserisk.detection.online_iforest import AnomalyResult
from pulserisk.market.candles import CandleSnapshot
from pulserisk.replay import build_replay_dataset, run_raw_score_replay


def make_candles(start: datetime, count: int) -> list[CandleSnapshot]:
    candles = []

    for index in range(count):
        price = Decimal("65000") + Decimal(index) / Decimal("10")
        candles.append(
            CandleSnapshot(
                exchange="binance",
                market_type="spot",
                symbol="BTCUSDT",
                interval="1m",
                open_time=start + timedelta(minutes=index),
                close_time=(
                    start
                    + timedelta(minutes=index + 1)
                    - timedelta(milliseconds=1)
                ),
                open=price,
                high=price + Decimal("5"),
                low=price - Decimal("5"),
                close=price + Decimal("1"),
                volume=Decimal("2"),
                quote_volume=Decimal("130000"),
                buy_volume=Decimal("1.2"),
                sell_volume=Decimal("0.8"),
                trade_count=10 + index % 3,
                is_finalized=True,
            )
        )

    return candles


class FakeDetector:
    window_size = 2048

    def __init__(self):
        self.bootstrapped = []
        self.processed = []

    def bootstrap(self, history):
        self.bootstrapped = list(history)
        self.samples_seen = len(self.bootstrapped)
        return self.samples_seen

    def process(self, features):
        self.processed.append(features)
        self.samples_seen += 1
        return AnomalyResult(
            score=0.5,
            is_warmup=False,
            samples_seen=self.samples_seen,
        )


def test_reconstructs_features_from_one_contiguous_segment():
    start = datetime(2026, 11, 23, 18, 30, tzinfo=UTC)
    dataset = build_replay_dataset(make_candles(start, 70))

    assert dataset.candle_count == 70
    assert len(dataset.segments) == 1
    assert dataset.segments[0].feature_count == 10
    assert len(dataset.feature_points) == 10
    assert dataset.gaps == ()

    first = dataset.feature_points[0].features
    last = dataset.feature_points[-1].features

    assert first.feature_time == start + timedelta(minutes=61)
    assert last.feature_time == start + timedelta(minutes=70)


def test_splits_gaps_and_does_not_build_windows_across_them():
    first_start = datetime(2026, 11, 23, 18, 30, tzinfo=UTC)
    first_segment = make_candles(first_start, 70)
    second_start = first_start + timedelta(minutes=75)
    second_segment = make_candles(second_start, 65)

    dataset = build_replay_dataset(first_segment + second_segment)

    assert [segment.candle_count for segment in dataset.segments] == [70, 65]
    assert [segment.feature_count for segment in dataset.segments] == [10, 5]
    assert len(dataset.feature_points) == 15

    assert len(dataset.gaps) == 1
    assert dataset.gaps[0].missing_minutes == 5

    first_segment_points = [
        point for point in dataset.feature_points if point.segment_id == 1
    ]
    second_segment_points = [
        point for point in dataset.feature_points if point.segment_id == 2
    ]

    assert len(first_segment_points) == 10
    assert len(second_segment_points) == 5
    assert (
        second_segment_points[0].features.feature_time
        == second_start + timedelta(minutes=61)
    )


def test_replay_bootstraps_then_scores_each_remaining_observation_once():
    start = datetime(2026, 11, 23, 18, 30, tzinfo=UTC)
    dataset = build_replay_dataset(make_candles(start, 75))
    detector = FakeDetector()

    replay = run_raw_score_replay(
        dataset,
        warmup_samples=5,
        detector_factory=lambda: detector,
    )

    assert replay.warmup_samples == 5
    assert len(detector.bootstrapped) == 5
    assert len(detector.processed) == 10
    assert len(replay.scores) == 10

    assert replay.scores[0].features.feature_time == (
        dataset.feature_points[5].features.feature_time
    )
    assert replay.scores[-1].samples_seen == 15
    assert all(score.raw_score == 0.5 for score in replay.scores)


def test_detector_state_continues_after_a_candle_data_gap():
    first_start = datetime(2026, 11, 23, 18, 30, tzinfo=UTC)
    candles = make_candles(first_start, 70)
    candles += make_candles(first_start + timedelta(minutes=75), 65)
    dataset = build_replay_dataset(candles)
    detector = FakeDetector()

    replay = run_raw_score_replay(
        dataset,
        warmup_samples=5,
        detector_factory=lambda: detector,
    )

    assert len(replay.scores) == 10
    assert sum(score.segment_id == 1 for score in replay.scores) == 5
    assert sum(score.segment_id == 2 for score in replay.scores) == 5
    assert detector.samples_seen == 15


def test_replay_requires_more_features_than_warmup_size():
    start = datetime(2026, 11, 23, 18, 30, tzinfo=UTC)
    dataset = build_replay_dataset(make_candles(start, 65))

    with pytest.raises(ValueError, match="more feature observations"):
        run_raw_score_replay(
            dataset,
            warmup_samples=len(dataset.feature_points),
            detector_factory=FakeDetector,
        )


def test_replay_rejects_warmup_larger_than_detector_window():
    start = datetime(2026, 11, 23, 18, 30, tzinfo=UTC)
    dataset = build_replay_dataset(make_candles(start, 2110))

    with pytest.raises(ValueError, match="cannot exceed the detector window"):
        run_raw_score_replay(
            dataset,
            warmup_samples=2049,
            detector_factory=FakeDetector,
        )


def test_replay_warmup_must_meet_detector_internal_requirement():
    class DetectorWithWarmup(FakeDetector):
        warmup_samples = 60

    start = datetime(2026, 11, 23, 18, 30, tzinfo=UTC)
    dataset = build_replay_dataset(make_candles(start, 85))

    with pytest.raises(ValueError, match="internal warmup requirement"):
        run_raw_score_replay(
            dataset,
            warmup_samples=20,
            detector_factory=DetectorWithWarmup,
        )


def test_replay_rejects_unfinalized_candles():
    start = datetime(2026, 11, 23, 18, 30, tzinfo=UTC)
    candles = make_candles(start, 61)
    candles[-1] = CandleSnapshot(
        **{
            **candles[-1].__dict__,
            "is_finalized": False,
        }
    )

    with pytest.raises(ValueError, match="finalized"):
        build_replay_dataset(candles)


def test_replay_rejects_duplicate_candle_timestamps():
    start = datetime(2026, 11, 23, 18, 30, tzinfo=UTC)
    candles = make_candles(start, 61)
    candles.append(candles[-1])

    with pytest.raises(ValueError, match="Duplicate candle timestamps"):
        build_replay_dataset(candles)



def test_reconstructs_features_in_chronological_order_for_unordered_candles():
    start = datetime(2026, 11, 23, 18, 30, tzinfo=UTC)
    chronological = make_candles(start, 75)
    unordered = chronological[::2] + chronological[1::2]

    dataset = build_replay_dataset(unordered)
    feature_times = [
        point.features.feature_time for point in dataset.feature_points
    ]

    assert feature_times == sorted(feature_times)
    assert feature_times[0] == start + timedelta(minutes=61)
    assert feature_times[-1] == start + timedelta(minutes=75)


def test_replay_rejects_candles_off_minute_boundaries():
    start = datetime(2026, 11, 23, 18, 30, tzinfo=UTC)
    candles = make_candles(start, 65)
    candles[40] = CandleSnapshot(
        **{
            **candles[40].__dict__,
            "open_time": start + timedelta(minutes=40, seconds=30),
        }
    )

    with pytest.raises(ValueError, match="minute boundaries"):
        build_replay_dataset(candles)
