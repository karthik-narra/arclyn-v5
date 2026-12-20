"""Development-only reliability study. No fitting, thresholding or evaluation on test."""
from .study import STATIC, GRAPH, HISTORY, SEED, cohort, disjoint, profile, encode
import json
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import matthews_corrcoef
from sklearn.model_selection import GroupKFold

from .protocol import families, fit, matrix, metrics, operating_point

DOCS = Path(__file__).resolve().parents[3] / "docs"


def measure(y, p, cut):
    k = min(20, len(y))
    # Expected hits under random tie breaking at the review boundary.
    boundary = np.sort(p)[-k]
    above = p > boundary
    hits = float(y[above].sum() + (k - above.sum()) * y[p == boundary].mean())
    result = metrics(y, p, cut) if len(np.unique(y)) == 2 else {}
    return dict(result, rows=len(y), positives=int(y.sum()), k=k, precision_at_k=hits/k,
                recall_at_k=hits/int(y.sum()) if y.sum() else None,
                mcc=float(matthews_corrcoef(y, p >= cut)) if result else None)


def study(name):
    raw = cohort(name, False)
    rows = disjoint(raw)
    train, val = ([r for r in rows if r["split"] == s] for s in ("train", "validation"))
    frozen = json.loads((DOCS / f"{name}-selection.json").read_bytes())
    if (profile(train) != frozen["train"] or profile(val) != frozen["validation"]
            or max(r["at"] for r in train) >= min(r["at"] for r in val)):
        raise ValueError("Development cohort drift")
    names = STATIC if name == "szz" else STATIC + GRAPH + HISTORY
    x, y, groups = matrix(train, names)
    vx, vy, repos = matrix(val, names)
    folds = list(GroupKFold(3).split(x, y, groups))
    estimators = families()
    estimators["histogram"] = (HistGradientBoostingClassifier(
        random_state=SEED, max_iter=60, early_stopping=False), {"max_leaf_nodes": [7]})
    estimators["weighted_logistic"] = estimators["logistic"]
    outputs = {}
    for tag, (estimator, grid) in estimators.items():
        config = dict(params={k: v[0] for k, v in grid.items()},
                      mode="balanced" if tag.startswith("weighted") else "plain")
        def predict(ix, features):
            model, cols = fit(x[ix], y[ix], estimator, config)
            return model.predict_proba(features[:, cols])[:, 1]
        oof = np.zeros(len(y))
        for tr, va in folds:
            oof[va] = predict(tr, x[va])
        outputs[tag] = (oof, predict(np.arange(len(y)), vx))
    # A fixed blend tests complementary linear and nonlinear rankings.
    outputs["blend"] = tuple((a+b)/2 for a, b in zip(outputs["logistic"], outputs["extra"]))
    oof, raw_scores = outputs["weighted_logistic"]
    sigmoid = LogisticRegression().fit(oof[:, None], y)
    outputs["sigmoid"] = tuple(sigmoid.predict_proba(p[:, None])[:, 1] for p in (oof, raw_scores))
    outputs["prior"] = np.full(len(y), y.mean()), np.full(len(vy), y.mean())
    reports = {}
    for tag, (tr, p) in outputs.items():
        cut = .5 if tag == "prior" else operating_point(y, tr, cap=.10)
        reports[tag] = dict(validation=measure(vy, p, cut), by_repository={
            repo: measure(vy[repos == repo], p[repos == repo], cut) for repo in sorted(set(repos))})
    return dict(train=profile(train), validation=profile(val), removed_ast=len(raw)-len(rows),
                features=names, models=reports)


if __name__ == "__main__":
    print(encode(dict(seed=SEED, **{k: study(k) for k in ("szz", "snapshot")})).decode(), end="")
