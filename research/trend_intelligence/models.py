import numpy as np
from config import BASE, DIRECTION, TREE, TREND, H
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier


def classifier(tree):
    return (
        XGBClassifier(**TREE)
        if tree
        else make_pipeline(StandardScaler(), LogisticRegression(C=0.5, max_iter=500))
    )


def direction(train, test):
    z = test.z
    yield "instant", np.eye(3)[np.where(z >= 1.25, 2, np.where(z <= -1.25, 0, 1))]
    yield "definition", np.eye(3)[test.side + 1]
    for tree in (False, True):
        model = classifier(tree).fit(train[DIRECTION], train.side + 1)
        yield ("tree" if tree else "logit"), model.predict_proba(test[DIRECTION])


def empirical(train, test):
    # Include boundary censoring at the last observed age.
    ep = train.groupby("episode").tail(1)
    length = (ep.age + ep.event.astype(int)).to_numpy()
    size = max(length.max(), test.age.max() + 60) + 1
    risk = np.bincount(length, minlength=size)[::-1].cumsum()[::-1]
    deaths = np.bincount(length[ep.event], minlength=size)
    km = np.cumprod(1 - deaths / np.maximum(risk, 1))
    age = test.age.to_numpy()
    uncond = np.tile(km[H], (len(age), 1))
    # Back off to pooled survival when the tail risk set is too small.
    cond = km[age[:, None] + H] / np.maximum(km[age, None], 1e-12)
    cond[risk[age + 1] < 10] = uncond[risk[age + 1] < 10]
    return uncond, cond


SPECS = {
    "strength": ["age", "strength", "weak"],
    "linearRaw": TREND + ["raw"],
    "linearBoth": TREND + ["raw", "rank"],
    "momentum": ["age", "aligned5"],
    "eight": BASE + ["age", "side"],
    "linear": TREND,
    "tree": TREND,
    "raw": TREND + ["raw"],
    "both": TREND + ["raw", "rank"],
}


def hazard(train, test, name):
    cols = SPECS[name]
    models = []
    haz = []
    for lo, hi in zip([0, *H[:-1]], H, strict=True):
        # Only complete at-risk intervals or observed failures.
        fail = train.event & (train.remaining <= hi)
        use = ((train.remaining > lo) | (~train.event & (train.remaining == lo))) & (
            train.follow >= hi
        )
        mod = classifier(name in ("tree", "raw", "both")).fit(
            train.loc[use, cols], fail[use].astype(int)
        )
        models.append(mod)
        haz.append(mod.predict_proba(test[cols])[:, 1])
    return np.cumprod(1 - np.column_stack(haz).astype(float), axis=1), models
