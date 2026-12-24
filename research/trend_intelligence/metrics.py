import numpy as np
from config import H
from sklearn.metrics import (
    confusion_matrix,
    precision_recall_fscore_support,
    roc_auc_score,
)


def ece(y, p):
    return np.abs(
        np.bincount(np.minimum((p * 10).astype(int), 9), weights=y - p)
    ).sum() / len(y)


def classify(x, p, name, m, cut):
    y = x.side.to_numpy() + 1
    a = p.argmax(1)
    for group, mask in [
        ("all", np.ones(len(y), bool)),
        ("transition", x.transition),
        ("small", x.log_return_1m.abs() <= cut),
    ]:
        t = y[mask]
        v = a[mask]
        pr, re, f, _ = precision_recall_fscore_support(
            t, v, labels=[0, 1, 2], zero_division=0
        )
        yield dict(
            month=m,
            model=name,
            group=group,
            n=len(t),
            macro=f.mean(),
            balanced=re.mean(),
            precision=str(pr.tolist()),
            recall=str(re.tolist()),
            matrix=str(confusion_matrix(t, v, labels=[0, 1, 2]).tolist()),
            ece=ece(t == v, p[mask].max(1)),
            brier=np.square(p[mask] - np.eye(3)[t]).sum(1).mean(),
            flip=(np.diff(a, prepend=a[0])[mask] != 0).mean(),
        )


def measure(d, p, name, m):
    for j, h in enumerate(H):
        y = (d.remaining.to_numpy() > h) | (
            ~d.event.to_numpy() & (d.remaining.to_numpy() == h)
        )
        s = p[:, j]
        yield dict(
            month=m,
            model=name,
            h=h,
            n=len(s),
            actual=y.mean(),
            forecast=s.mean(),
            brier=np.mean((y - s) ** 2),
            ece=ece(y, s),
            auc=roc_auc_score(y, s) if len(np.unique(y)) == 2 else np.nan,
        )


def explain(d, mods, name, m):
    from models import SPECS

    for h, model in zip(H, mods, strict=True):
        cols = SPECS[name]
        sample = d[cols]
        if name == "tree":
            import xgboost as xgb

            sv = model.get_booster().predict(xgb.DMatrix(sample), pred_contribs=True)[
                :, :-1
            ]
        else:
            # Exact interventional linear SHAP in log odds, training mean reference.
            sv = model[0].transform(sample) * model[1].coef_[0]
            np.testing.assert_allclose(
                sv.sum(axis=1) + model[1].intercept_[0],
                model.decision_function(sample),
                atol=1e-7,
            )
        for j, col in enumerate(cols):
            yield dict(
                month=m,
                h=h,
                feature=col,
                mean_abs=abs(sv[:, j]).mean(),
                last_contribution=sv[-1, j],
                last_value=sample.iloc[-1, j],
                last_time=d.time.iloc[-1],
            )
