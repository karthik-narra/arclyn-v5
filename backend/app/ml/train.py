"""Offline comparison. Freeze all decisions before using the test partition."""
import os
for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[name] = "1"

import json
import platform
import time
from datetime import datetime, timezone
from importlib.metadata import version

import numpy as np
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier, GradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.model_selection import GroupKFold
from sklearn.utils.class_weight import compute_sample_weight
from xgboost import XGBClassifier

from .acquire import ROOT
from .dataset import load, SEED, SPLITS
from .evaluation import evaluate, threshold, uncertainty
from .export import export
from .features import NAMES
from .preprocessing import arrays, pipeline
from . import registry


def candidates():
    opts = dict(random_state=SEED, n_estimators=80)
    return {
        "dummy": (DummyClassifier(strategy="prior"), {}),
        "logistic": (LogisticRegression(max_iter=500, random_state=SEED), {"C": [0.1, 1.0]}),
        "forest": (RandomForestClassifier(**opts, n_jobs=1, min_samples_leaf=5), {"max_depth": [4, 8]}),
        "gradient": (GradientBoostingClassifier(**opts, learning_rate=0.05, min_samples_leaf=5),
                     {"max_depth": [1, 2]}),
        "xgboost": (XGBClassifier(**opts, n_jobs=1, base_score=0.5, learning_rate=0.05,
                                 tree_method="hist", device="cpu"), {"max_depth": [2, 4]}),
    }


def fit_family(name, estimator, grid, train):
    x, y, groups = train
    cv = list(GroupKFold(n_splits=3).split(x, y, groups))
    params = [{key: option} for key, choices in grid.items() for option in choices] or [{}]

    def fit(ix, config):
        model = pipeline(estimator.set_params(**config))
        weights = {} if name == "dummy" else {
            "model__sample_weight": compute_sample_weight("balanced", y[ix])}
        return model.fit(x[ix], y[ix], **weights)

    trials = []
    for config in params:
        scores = []
        for tr, va in cv:
            if len(np.unique(y[tr])) != 2 or len(np.unique(y[va])) != 2:
                raise ValueError("Both labels required in CV")
            pred = fit(tr, config).predict_proba(x[va])[:, 1]
            scores.append(float(average_precision_score(y[va], pred)))
        trials.append(dict(parameters=config, fold_ap=scores, mean_ap=float(np.mean(scores))))
    best = max(trials, key=lambda t: t["mean_ap"])
    return fit(np.arange(len(y)), best["parameters"]), trials, best["parameters"]


def prediction(model, state, x):
    scores = model.predict_proba(x)[:, 1].astype(float)
    if state:
        filled = np.where(np.isnan(x), state["median"], x)
        portable = np.array([registry.score(state, row) for row in filled])
        np.testing.assert_allclose(scores, portable, rtol=0, atol=2e-6)
        return portable
    return scores


def benchmark(rows):
    start = time.perf_counter()
    train, val, test = [arrays([r for r in rows if r["split"] == s]) for s in SPLITS]
    comparison, models = {}, {}
    for family, (estimator, grid) in candidates().items():
        before = time.perf_counter()
        fitted, trials, config = fit_family(family, estimator, grid, train)
        state = None if family == "dummy" else export(fitted, family, train[0])
        scores = prediction(fitted, state, val[0])
        cut = threshold(val[1], scores)
        comparison[family] = dict(cv=trials, selected_parameters=config, threshold=cut,
                                  validation=evaluate(val[1], scores, cut),
                                  fit_validation_seconds=round(time.perf_counter() - before, 4))
        models[family] = fitted, state
        if time.perf_counter() - start > 300:
            raise TimeoutError("Training budget exhausted")
    winner = max(comparison, key=lambda k: comparison[k]["validation"]["average_precision"])
    fitted, selected = models[winner]
    importance = permutation_importance(fitted, val[0], val[1], scoring="average_precision",
                                        random_state=SEED, n_repeats=8, n_jobs=1)
    global_effects = sorted([
        dict(feature=k, mean_ap_drop=float(v), sd=float(sd))
        for k, v, sd in zip(NAMES, importance.importances_mean, importance.importances_std)
    ], key=lambda r: -r["mean_ap_drop"])

    # No decisions about family, hyperparameters or threshold below this point.
    x, y, groups = test
    for family, (model, state) in models.items():
        scores = prediction(model, state, x)
        report = comparison[family]
        report["test"] = evaluate(y, scores, report["threshold"])
        if family == winner:
            report["uncertainty"] = uncertainty(y, scores, groups, SEED)
            report["projects"] = {}
            for project in np.unique(groups):
                mask = groups == project
                report["projects"][str(project)] = dict(
                    rows=int(mask.sum()), positives=int(y[mask].sum()),
                    metrics=evaluate(y[mask], scores[mask], report["threshold"])
                    if len(np.unique(y[mask])) == 2 else None,
                )
    eligible = winner != "dummy" and all(
        comparison[winner][split]["average_precision"] > comparison["dummy"][split]["average_precision"]
        and comparison[winner][split]["roc_auc"] > 0.5
        for split in ("validation", "test")
    )
    return selected, dict(winner=winner, validated=eligible, global_importance=global_effects,
                          comparison=comparison, elapsed_seconds=round(time.perf_counter() - start, 3))


def main():
    rows, manifest = load()
    state, results = benchmark(rows)
    family = results["winner"]
    report = dict(results, dataset=manifest, seed=SEED, trained_at=datetime.now(timezone.utc).isoformat(),
                  model_version=f"defectors-{family}-v1-{manifest['sha256'][:10]}",
                  config=dict(group_folds=3, selection="validation average precision",
                              threshold="validation F1", weights="balanced per training fold",
                              preprocessing=["median", "log1p", "standardize"],
                              estimators={k: str(v[0]) for k, v in candidates().items()}),
                  dependencies={p: version(p) for p in (
                      "scikit-learn", "numpy", "scipy", "xgboost", "pyarrow", "networkx"
                  )} | {"python": platform.python_version()})
    if results["validated"] and not registry.ARTIFACT.exists():
        registry.save(dict(state, report=report, validated=True,
                           threshold=report["comparison"][family]["threshold"]))
    output = ROOT / "docs" / "ml-results.json"
    if output.exists():
        output = ROOT / "models" / "v1-reproduction.json"
        output.parent.mkdir(exist_ok=True)
    output.write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(family, results["validated"], results["elapsed_seconds"])


if __name__ == "__main__":
    main()
