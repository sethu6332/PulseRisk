import pytest

from pulserisk.detection.calibration import OnlineScoreCalibrator


def test_historical_score_fitting():
    calibrator = OnlineScoreCalibrator(window_size=10, min_calibration_samples=5)

    count = calibrator.fit([0.1, 0.2, 0.3, 0.4])

    assert count == 4
    assert calibrator.samples_seen == 4


def test_high_score_generates_alert():
    calibrator = OnlineScoreCalibrator(
        window_size=10,
        min_calibration_samples=5,
        alert_threshold=0.8,
    )
    calibrator.fit([0.1, 0.2, 0.3, 0.4, 0.5])

    result = calibrator.process(0.9)

    assert result.is_ready
    assert result.calibrated_score == pytest.approx(5 / 6)
    assert result.is_anomaly


def test_low_score_does_not_generate_alert():
    calibrator = OnlineScoreCalibrator(
        window_size=10,
        min_calibration_samples=5,
    )
    calibrator.fit([0.1, 0.2, 0.3, 0.4, 0.5])

    result = calibrator.process(0.2)

    assert result.is_ready
    assert not result.is_anomaly


def test_alerts_disabled_during_warmup():
    calibrator = OnlineScoreCalibrator(
        window_size=10,
        min_calibration_samples=5,
    )

    result = calibrator.process(0.9)

    assert not result.is_ready
    assert not result.is_anomaly


def test_invalid_score_rejected():
    calibrator = OnlineScoreCalibrator()

    with pytest.raises(ValueError):
        calibrator.process(float("nan"))


def test_invalid_configuration_rejected():
    with pytest.raises(ValueError):
        OnlineScoreCalibrator(window_size=10, min_calibration_samples=20)
