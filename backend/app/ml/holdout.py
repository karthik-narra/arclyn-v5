"""Paired, locked evaluation for the two endpoints. No fitting in this module."""
import json
import sys

import numpy as np

from .dataset import SEED, load
from .evaluation import uncertainty
from .protocol import metrics
from .study import DATA, REPLAY, cohort, digest, disjoint, encode, profile, reference, score_rows


def audit(y, scores, cut):
    """Verify tied-score AP, linear PR area and ROC area using cumulative counts."""
    result = metrics(y, scores, cut)
    order = np.argsort(-scores)
    ends = np.r_[scores[order][1:] != scores[order][:-1], True]
    tp = y[order].cumsum()[ends]
    n = np.arange(1, len(y) + 1)[ends]
    recall = np.r_[0., tp / y.sum()]
    precision = np.r_[1., tp / n]
    fpr = np.r_[0., (n - tp) / (len(y) - y.sum())]
    np.testing.assert_allclose(
        [result["average_precision"], result["pr_auc"], result["roc_auc"]],
        [(np.diff(recall)*precision[1:]).sum(), np.trapezoid(precision, recall),
         np.trapezoid(recall, fpr)], atol=1e-10)
    positives = scores >= cut
    bins = np.digitize(scores, np.arange(1, 10) / 10)
    total_gap = np.abs(np.bincount(bins, weights=y) - np.bincount(bins, weights=scores)).sum()
    np.testing.assert_allclose(result["ece10"], total_gap / len(y), atol=1e-10)
    a = int(y[positives].sum())
    b, c = int(positives.sum() - a), int(y.sum() - a)
    d = len(y) - a - b - c
    if result["confusion"] != [[d, b], [c, a]]:
        raise ValueError("Confusion matrix mismatch")
    tpr, tnr = a/(a+c), d/(b+d)
    np.testing.assert_allclose(
        [result[k] for k in ("accuracy", "precision", "recall", "f1", "balanced_accuracy",
                             "fpr", "fnr", "brier", "log_loss")],
        [(a+d)/len(y), a/max(1, a+b), tpr, 2*a/(2*a+b+c), (tpr+tnr)/2,
         1-tnr, 1-tpr, np.mean((y-scores)**2),
         -np.log(np.clip(np.where(y==1, scores, 1-scores), 1e-12, 1-1e-12)).mean()], atol=1e-8)
    return result


def evaluate_locked(study):
    report_path = REPLAY / f"{study}-selection.json"
    report = json.loads(report_path.read_bytes())
    states = (REPLAY / f"{study}-states.json").read_bytes()
    if digest(states) != report["states_sha256"]:
        raise ValueError("Frozen states changed")
    states = json.loads(states)
    base = reference()
    prior = disjoint(cohort(study, False))
    for split in ("train", "validation"):
        if report[split] != profile([r for r in prior if r["split"] == split]):
            raise ValueError("Development rows changed")
    held = cohort(study, True)
    rows = disjoint(held, prior)
    original = load()[0]
    archived = {r["ast"] for r in original}
    rows = [r for r in rows if r["ast"] not in archived]
    if (max(r["at"] for r in prior) >= min(r["at"] for r in rows)
            or any(r["split"] != "test" for r in rows)):
        raise ValueError("Invalid holdout chronology")
    for field in ("ast", "commit"):
        if {r[field] for r in rows} & {r[field] for r in original}:
            raise ValueError("Old cohort overlap")
    if {(r["repo"], r["path"]) for r in rows} & {(r["repo"], r["path"]) for r in original}:
        raise ValueError("Prior path overlap")
    y = np.array([r["label"] for r in rows])
    groups = np.array([r["repo"] for r in rows])
    old_scores = score_rows(base, rows)
    prevalence = report["train"]["positives"] / report["train"]["rows"]
    prior_scores = np.full(len(y), prevalence)
    comparison = dict(
        majority=audit(y, np.zeros(len(y)), 0.5),
        prior=audit(y, prior_scores, 0.5),
        all_positive=audit(y, prior_scores, prevalence),
        v1=audit(y, old_scores, base["threshold"]),
        threshold_only=audit(y, old_scores, report["threshold_only_validation"]["threshold"]),
    )
    for tag, state in states.items():
        comparison[tag] = audit(y, score_rows(state, rows), state["threshold"])
    winner = report["winner"]
    state = states[winner]
    scores = score_rows(state, rows)
    threshold = state["threshold"]
    per_project = {}
    for repo in sorted(set(groups)):
        mask = groups == repo
        per_project[repo] = dict(
            n=int(mask.sum()), positive=int(y[mask].sum()),
            old=audit(y[mask], old_scores[mask], base["threshold"])
            if len(set(y[mask])) > 1 else None,
            new=audit(y[mask], scores[mask], threshold)
            if len(set(y[mask])) > 1 else None)
    result = dict(selection_hash=digest(report_path.read_bytes()), holdout=profile(rows),
                  dropped_duplicate_ast=len(held)-len(rows), comparison=comparison,
                  winner=winner, by_project=per_project, uncertainty=uncertainty(y, scores, groups, SEED))
    if study == "snapshot":
        result["cohorts"] = {s: json.loads((DATA / (s+"-pins.json")).read_bytes())
                             for s in ("train", "validation", "test")}
    else:
        result["samples"] = {s: json.loads((DATA / (s+".json")).read_bytes())
                             for s in ("development", "holdout")}
    target = REPLAY / f"{study}-evaluation.json"
    with target.open("xb") as f:
        f.write(encode(result))
    print(study, result["holdout"], winner, comparison[winner], flush=True)


if __name__ == "__main__":
    if sys.argv[1:] not in (["szz"], ["snapshot"]):
        raise SystemExit("Choose szz or snapshot")
    evaluate_locked(sys.argv[1])
