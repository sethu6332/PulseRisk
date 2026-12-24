import numpy as np
import pandas as pd
from analysis import bounds
from data import features, outcomes, states
from models import empirical


def test_confirmation():
    assert states([2, 2, 2, 0.4, 0.2, 0.2, 0.2, -2, -2, -2, 2, 2, 2]).tolist() == [
        0,
        0,
        1,
        1,
        1,
        1,
        0,
        0,
        0,
        -1,
        -1,
        -1,
        1,
    ]


def test_censor():
    x = outcomes(pd.DataFrame(dict(episode=[1, 1, 2, 2], age=[0, 1, 0, 1])))
    assert x.remaining.tolist() == [2, 1, 1, 0]
    assert x.event.tolist() == [True, True, False, False]


def test_prefix():
    t = np.arange(180)
    x = pd.DataFrame(dict(close=np.exp(np.sin(t / 12) * 0.01), volatility_1h=0.001))
    pd.testing.assert_frame_equal(features(x).iloc[:120], features(x.iloc[:120]))


def test_bounds():
    b = bounds(np.array([[0.8, 0.6, 0.51, 0.5], [0.9, 0.8, 0.7, 0.6]]), 0.5)
    assert b[0] == 60 and np.isnan(b[1])


def test_km():
    d = pd.DataFrame(
        dict(episode=range(20), age=[4] * 10 + [15] * 10, event=[True] * 20)
    )
    u, c = empirical(d, pd.DataFrame(dict(age=[0, 5])))
    assert np.allclose(u[0], [0.5, 0.5, 0, 0])
    assert np.allclose(c[1], [1, 0, 0, 0])
