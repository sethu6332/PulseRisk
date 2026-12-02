import pytest

from pulserisk.detection.severity import classify_severity


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (0.50, None),
        (0.9899, None),
        (0.9900, "medium"),
        (0.9949, "medium"),
        (0.9950, "high"),
        (0.9989, "high"),
        (0.9990, "critical"),
        (1.0, "critical"),
    ],
)
def test_classify_severity(score, expected):
    assert classify_severity(score) == expected


@pytest.mark.parametrize("score", [-0.1, 1.1])
def test_invalid_score_rejected(score):
    with pytest.raises(ValueError):
        classify_severity(score)
