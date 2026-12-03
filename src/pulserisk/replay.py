from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite

from pulserisk.detection.online_iforest import (
    AnomalyResult,
    OnlineMarketDetector,
)
from pulserisk.features.market_features import (
    MarketFeatures,
    compute_market_features,
)
from pulserisk.market.candles import CandleSnapshot

ONE_MINUTE = timedelta(minutes=1)
FEATURE_WINDOW_CANDLES = 61


@dataclass(frozen=True)
class ReplayGap:
    """A period with no finalized one-minute candle observations."""

    previous_candle_time: datetime
    next_candle_time: datetime
    missing_minutes: int


@dataclass(frozen=True)
class ReplaySegmentSummary:
    """Data coverage and feature-window counts for one contiguous segment."""

    segment_id: int
    candle_count: int
    first_candle_time: datetime
    last_candle_time: datetime
    feature_count: int


@dataclass(frozen=True)
class ReplayFeaturePoint:
    """A feature vector and the contiguous candle segment that produced it."""

    segment_id: int
    features: MarketFeatures


@dataclass(frozen=True)
class ReplayDataset:
    """In-memory replay input reconstructed from finalized candles."""

    symbol: str
    candle_count: int
    feature_points: tuple[ReplayFeaturePoint, ...]
    segments: tuple[ReplaySegmentSummary, ...]
    gaps: tuple[ReplayGap, ...]


@dataclass(frozen=True)
class ReplayScore:
    """A raw detector score produced during chronological replay."""

    segment_id: int
    features: MarketFeatures
    raw_score: float
    samples_seen: int


@dataclass(frozen=True)
class RawScoreReplay:
    """Raw-score replay output; calibration and alert persistence are excluded."""

    warmup_samples: int
    scores: tuple[ReplayScore, ...]


def _validate_candles(candles: Sequence[CandleSnapshot]) -> list[CandleSnapshot]:
    if not candles:
        raise ValueError("At least one candle is required for replay.")

    ordered = sorted(candles, key=lambda candle: candle.open_time)
    first = ordered[0]

    for candle in ordered:
        if candle.interval != "1m":
            raise ValueError("Replay input must contain only 1m candles.")

        if not candle.is_finalized:
            raise ValueError("Replay input must contain only finalized candles.")

        if candle.open_time.tzinfo is None or candle.open_time.utcoffset() is None:
            raise ValueError("Candle timestamps must be timezone-aware.")

        if (
            candle.exchange != first.exchange
            or candle.market_type != first.market_type
            or candle.symbol != first.symbol
        ):
            raise ValueError("All replay candles must belong to one market.")

        if candle.open_time.second != 0 or candle.open_time.microsecond != 0:
            raise ValueError("Candle open times must align to minute boundaries.")

    for previous, current in zip(ordered, ordered[1:], strict=False):
        delta = current.open_time - previous.open_time

        if delta <= timedelta(0):
            raise ValueError("Duplicate candle timestamps are not allowed.")

        if delta % ONE_MINUTE != timedelta(0):
            raise ValueError("Candle timestamps must be aligned to whole minutes.")

    return ordered


def build_replay_dataset(
    candles: Sequence[CandleSnapshot],
) -> ReplayDataset:
    """Reconstruct feature windows without crossing missing-candle gaps.

    The detector state is not reset between contiguous segments. A gap creates
    no synthetic candle or feature observation; the next valid segment resumes
    with the state accumulated from earlier observations.
    """

    ordered = _validate_candles(candles)
    segments: list[list[CandleSnapshot]] = []
    gaps: list[ReplayGap] = []
    current_segment = [ordered[0]]

    for previous, current in zip(ordered, ordered[1:], strict=False):
        delta = current.open_time - previous.open_time

        if delta == ONE_MINUTE:
            current_segment.append(current)
            continue

        segments.append(current_segment)
        current_segment = [current]
        gaps.append(
            ReplayGap(
                previous_candle_time=previous.open_time,
                next_candle_time=current.open_time,
                missing_minutes=int(delta.total_seconds() // 60) - 1,
            )
        )

    segments.append(current_segment)

    feature_points: list[ReplayFeaturePoint] = []
    segment_summaries: list[ReplaySegmentSummary] = []

    for segment_id, segment in enumerate(segments, start=1):
        feature_count = max(0, len(segment) - FEATURE_WINDOW_CANDLES + 1)

        segment_summaries.append(
            ReplaySegmentSummary(
                segment_id=segment_id,
                candle_count=len(segment),
                first_candle_time=segment[0].open_time,
                last_candle_time=segment[-1].open_time,
                feature_count=feature_count,
            )
        )

        for end_index in range(FEATURE_WINDOW_CANDLES - 1, len(segment)):
            window = segment[
                end_index - FEATURE_WINDOW_CANDLES + 1 : end_index + 1
            ]
            features = compute_market_features(window)
            feature_points.append(
                ReplayFeaturePoint(
                    segment_id=segment_id,
                    features=features,
                )
            )

    return ReplayDataset(
        symbol=ordered[0].symbol,
        candle_count=len(ordered),
        feature_points=tuple(feature_points),
        segments=tuple(segment_summaries),
        gaps=tuple(gaps),
    )


def run_raw_score_replay(
    dataset: ReplayDataset,
    *,
    warmup_samples: int = 2048,
    detector_factory: Callable[[], OnlineMarketDetector] = OnlineMarketDetector,
) -> RawScoreReplay:
    """Run score-before-update detection over an ordered feature history.

    The initial observations only bootstrap the detector. Every later feature
    is passed once to OnlineMarketDetector.process(), which scores before
    updating the online model. This baseline deliberately does not calibrate
    scores or write model scores/alerts to PostgreSQL.
    """

    if warmup_samples < 1:
        raise ValueError("Warmup samples must be positive.")

    points = dataset.feature_points

    if len(points) <= warmup_samples:
        raise ValueError(
            "Replay requires more feature observations than the warmup size."
        )

    feature_times = [point.features.feature_time for point in points]

    if any(
        current <= previous
        for previous, current in zip(feature_times, feature_times[1:], strict=False)
    ):
        raise ValueError("Replay feature timestamps must be strictly increasing.")

    detector = detector_factory()
    detector_window = getattr(detector, "window_size", None)

    if detector_window is not None and warmup_samples > detector_window:
        raise ValueError("Warmup samples cannot exceed the detector window size.")

    detector_warmup = getattr(detector, "warmup_samples", None)

    if detector_warmup is not None and warmup_samples < detector_warmup:
        raise ValueError(
            "Replay warmup must meet the detector's internal warmup requirement."
        )

    bootstrap_count = detector.bootstrap(
        [point.features for point in points[:warmup_samples]]
    )

    if bootstrap_count != warmup_samples:
        raise RuntimeError(
            "Detector bootstrap count does not match requested warmup size."
        )

    scores: list[ReplayScore] = []

    for point in points[warmup_samples:]:
        result: AnomalyResult = detector.process(point.features)

        if result.is_warmup or result.score is None:
            raise RuntimeError(
                "Detector unexpectedly returned a warmup result after bootstrap."
            )

        raw_score = float(result.score)

        if not isfinite(raw_score) or not 0.0 <= raw_score <= 1.0:
            raise ValueError(f"Detector returned an invalid score: {raw_score}")

        scores.append(
            ReplayScore(
                segment_id=point.segment_id,
                features=point.features,
                raw_score=raw_score,
                samples_seen=result.samples_seen,
            )
        )

    return RawScoreReplay(
        warmup_samples=warmup_samples,
        scores=tuple(scores),
    )
