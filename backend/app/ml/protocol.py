"""V2 selection rules. All fitted decisions precede access to holdout rows."""
import numpy as np
from sklearn.base import clone
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.feature_selection import f_classif
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_curve
from sklearn.model_selection import GroupKFold
from sklearn.utils.class_weight import compute_sample_weight

from .dataset import SEED
from .evaluation import evaluate
from .preprocessing import pipeline
from .train import candidates


def operating_point(y, scores, cap=0.25):
    """Maximize recall under a validation FPR ceiling, then minimize FPR."""
    fpr, tpr, cuts = roc_curve(y, scores, drop_intermediate=False)
    valid = np.flatnonzero((fpr <= cap) & np.isfinite(cuts))
    if not len(valid) or not np.any(tpr[valid]):
        return float(np.nextafter(max(scores), np.inf))
    return float(cuts[valid[np.argmax(tpr[valid])]])


def metrics(y, scores, cut):
    result = evaluate(y, scores, cut)
    bins = np.minimum((scores * 10).astype(int), 9)
    result["ece10"] = float(sum(np.abs((scores[bins == i] - y[bins == i]).sum())
                                 for i in range(10)) / len(y))
    result["mean_score"] = float(np.mean(scores))
    result["threshold"] = cut
    return result


def calibrate(scores, params):
    if params is None:
        return scores
    slope, intercept = params
    return 1 / (1 + np.exp(-np.clip(slope * scores + intercept, -50, 50)))


def families():
    result = candidates()
    del result["dummy"]
    result["extra"] = (ExtraTreesClassifier(n_estimators=80, n_jobs=1, random_state=SEED,
                                             min_samples_leaf=5), {"max_depth": [5, 10]})
    return result


def matrix(rows, names):
    x = np.asarray([[r["features"].get(k, np.nan) for k in names] for r in rows], dtype=float)
    return x, np.array([r["label"] for r in rows]), np.array([r["repo"] for r in rows])


def training_indices(y, mode):
    ix = np.arange(len(y))
    if mode != "resample":
        return ix
    rng = np.random.default_rng(SEED)
    minority = np.flatnonzero(y == np.argmin(np.bincount(y)))
    return np.concatenate((ix, rng.choice(minority, size=len(y) - 2 * len(minority))))


def fit(x, y, estimator, config):
    cols = np.arange(x.shape[1])
    mode = config["mode"]
    if mode == "select":
        complete = np.nan_to_num(x, nan=0)
        valid = np.flatnonzero(np.ptp(complete, axis=0))
        f, _ = f_classif(complete[:, valid], y)
        cols = valid[np.argsort(-np.nan_to_num(f), kind="stable")[:8]]
    ix = training_indices(y, mode)
    weights = {} if mode != "balanced" else {
        "model__sample_weight": compute_sample_weight("balanced", y)}
    model = pipeline(clone(estimator).set_params(**config["params"]))
    return model.fit(x[ix][:, cols], y[ix], **weights), cols


def grouped_search(train, val, estimator, grid, names, simple=False):
    x, y, groups = matrix(train, names)
    vx, vy, _ = matrix(val, names)
    folds = list(GroupKFold(3).split(x, y, groups))
    key, options = next(iter(grid.items()))
    trials, best = [], None
    configs = [(options[0], "plain")] if simple else [
        (v, mode) for v in options for mode in ("plain", "balanced", "resample", "select")]
    for v, mode in configs:
        config = dict(params={key: v}, mode=mode)
        oof = np.zeros(len(y))
        ap = []
        for tr, va in folds:
            if len(np.unique(y[tr])) < 2 or len(np.unique(y[va])) < 2:
                raise ValueError("Insufficient fold support")
            fitted, cols = fit(x[tr], y[tr], estimator, config)
            oof[va] = fitted.predict_proba(x[va][:, cols])[:, 1]
            ap.append(float(average_precision_score(y[va], oof[va])))
        trial = dict(config, cv_ap=float(np.mean(ap)), folds=ap)
        trials.append(trial)
        if best is None or trial["cv_ap"] > best[0]["cv_ap"]:
            best = trial, oof
    choice, oof = best
    fitted, cols = fit(x, y, estimator, choice)
    raw = fitted.predict_proba(vx[:, cols])[:, 1].astype(float)
    sigmoid = LogisticRegression(C=1, max_iter=500).fit(oof[:, None], y)
    params = [float(sigmoid.coef_[0, 0]), float(sigmoid.intercept_[0])]
    calibrated = calibrate(raw, params)
    losses = dict(raw=float(brier_score_loss(vy, raw)),
                  sigmoid=float(brier_score_loss(vy, calibrated)))
    if losses["raw"] <= losses["sigmoid"] or params[0] <= 0:
        params = None
    return fitted, cols, dict(trials=trials, best=choice, brier=losses, calibration=params)
