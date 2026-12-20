"""Development experiment and independent replay of both locked v1 policies."""
from .study import SEED, NAMES, cohort, disjoint, reference, score_rows, encode
import json
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold, cross_val_predict

from .dataset import load
from .holdout import audit
from .prediction import LOWER_FP_THRESHOLD
from .preprocessing import pipeline
from .protocol import matrix, operating_point


def run():
    dev = disjoint(cohort("szz", False))
    train = [r for r in dev if r["split"] == "train"]
    valid = [r for r in dev if r["split"] == "validation"]
    if max(r["at"] for r in train) >= min(r["at"] for r in valid):
        raise ValueError("Chronology mismatch")
    for row in dev:
        f = row["features"]
        f["imports_per_line"] = f["imports"] / max(1, f["code_lines"])
        f["peak_share"] = f["cyclomatic_max"] / max(1, f["cyclomatic_sum"])
        f["nesting_load"] = f["nesting_max"] * f["decisions_per_line"]
    extra = ("imports_per_line", "peak_share", "nesting_load")
    scores = {}
    for tag, names, estimator in [
        ("linear", NAMES, LogisticRegression(C=.1, random_state=SEED)),
        ("ratios", NAMES + extra, LogisticRegression(C=.1, random_state=SEED)),
        ("histogram", NAMES + extra, HistGradientBoostingClassifier(
            max_leaf_nodes=7, max_iter=60, l2_regularization=2, early_stopping=False, random_state=SEED)),
    ]:
        x, y, groups = matrix(train, names)
        v, target, _ = matrix(valid, names)
        model = pipeline(estimator)
        oof = cross_val_predict(model, x, y, groups=groups, cv=GroupKFold(3),
                                method="predict_proba")[:, 1]
        cut = operating_point(y, oof, cap=.15)
        pred = model.fit(x, y).predict_proba(v)[:, 1]
        scores[tag] = audit(target, pred, cut)
    scores["prior"] = audit(target, np.full(len(target), y.mean()), .5)

    # Replay only the pre-existing signed model. No candidate touches these rows.
    old = {r["ast"] for r in load()[0]}
    rows = [r for r in disjoint(cohort("szz", True), dev) if r["ast"] not in old]
    base = reference()
    frozen = json.loads((Path(__file__).parents[3] / "docs/szz-evaluation.json").read_bytes())
    p = score_rows(base, rows)
    labels = np.array([r["label"] for r in rows])
    replay = {}
    for name, cut in [("v1", base["threshold"]), ("threshold_only", LOWER_FP_THRESHOLD)]:
        result = audit(labels, p, cut)
        for metric, expected in frozen["comparison"][name].items():
            np.testing.assert_allclose(result[metric], expected, atol=1e-10, rtol=0)
        replay[name] = result
    return dict(seed=SEED, validation=scores, frozen=replay)


if __name__ == "__main__":
    print(encode(run()).decode())
