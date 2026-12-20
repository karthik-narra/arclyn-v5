"""Two-stage research protocol. Freeze candidates before accessing held-out rows."""
import os
for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[key] = "1"

from collections import Counter
from datetime import datetime, timezone
import json
import sys
import time

import numpy as np
from sklearn.inspection import permutation_importance

from . import registry
from .acquire import DATA, digest
from .additional import baseline, read_rows
from .dataset import SEED
from .export import export
from .features import NAMES
from .protocol import calibrate, families, grouped_search, matrix, metrics, operating_point
from .study_features import STATIC, GRAPH, HISTORY


def encode(obj):
    return (json.dumps(obj, sort_keys=True, allow_nan=False, indent=2) + "\n").encode()


def reference():
    frozen = baseline()
    model = registry.load()
    # Signing keys, training time and runtime metadata vary across reproductions.
    params = {k: v for k, v in model.items() if k != "report"}
    if (model["report"]["model_version"] != frozen["model_version"]
            or model["report"]["dataset"] != frozen["dataset"]
            or digest(encode(params)) != "3f31e8448adfd66373949c036edbb64cf55014229e91a3932be2aba61388820a"):
        raise ValueError("Frozen baseline required")
    return model


REPLAY = DATA / "reproduction"


def cohort(study, test):
    source = ["holdout" if test else "development"] if study == "szz" else [
        "snapshots-" + s for s in (("test",) if test else ("train", "validation"))]
    return [r for name in source for r in read_rows(name)]


def disjoint(rows, prior=()):
    seen = {r["ast"] for r in prior}
    assigned = {}
    paths = set()
    out = []
    for r in [*prior, *rows]:
        for k in ("repo", "commit"):
            if assigned.setdefault(r[k], r["split"]) != r["split"]:
                raise ValueError("Cross-partition group overlap")
        identity = r["repo"], r["path"]
        if identity in paths:
            raise ValueError("Repeated file")
        paths.add(identity)
    for r in rows:
        if r["ast"] not in seen:
            out.append(r)
            seen.add(r["ast"])
    return out


def profile(rows):
    return dict(rows=len(rows), positives=sum(r["label"] for r in rows),
                repositories=dict(Counter(r["repo"] for r in rows)),
                first=min(r["at"] for r in rows), last=max(r["at"] for r in rows),
                sha256=digest(encode(rows)))


def score_rows(state, rows):
    return np.array([registry.score(state, [r["features"].get(k) for k in state["features"]])
                     for r in rows])


def select(study):
    start = time.perf_counter()
    REPLAY.mkdir(parents=True, exist_ok=True)
    if (REPLAY / f"{study}-evaluation.json").exists():
        raise FileExistsError("Replay already recorded")
    base = reference()
    rows = disjoint(cohort(study, False))
    train, val = [[r for r in rows if r["split"] == part] for part in ("train", "validation")]
    if max(r["at"] for r in train) >= min(r["at"] for r in val):
        raise ValueError("Future information")
    y = np.array([r["label"] for r in val])
    old = score_rows(base, val)
    old_cut = operating_point(y, old)
    trials, states = {}, {}
    names = STATIC if study == "szz" else STATIC + GRAPH + HISTORY
    specs = [(key, key, names) for key in families()]
    for tag, subset in [("original13", NAMES), ("static", STATIC),
                        ("graph", STATIC + GRAPH), ("history", STATIC + HISTORY)]:
        if set(subset) <= set(names):
            specs.append((tag, "logistic", subset))
    for tag, family, columns in specs:
        if time.perf_counter() - start > 600:
            raise TimeoutError("Study budget")
        fitted, ix, trial = grouped_search(train, val, *families()[family], columns, simple=tag != family)
        subset = [columns[i] for i in ix]
        tx, _, _ = matrix(train, subset)
        vx, _, _ = matrix(val, subset)
        state = export(fitted, family, tx, subset)
        state.update(schema="python-file-v2" if study == "szz" else "snapshot-v1",
                     calibration=trial["calibration"])
        scores = score_rows(state, val)
        np.testing.assert_allclose(scores, calibrate(fitted.predict_proba(vx)[:, 1], trial["calibration"]),
                                   atol=2e-6, rtol=0)
        cut = operating_point(y, scores)
        state["threshold"] = cut
        trial.update(features=subset, validation=metrics(y, scores, cut),
                     tradeoff=[metrics(y, scores, operating_point(y, scores, cap))
                               for cap in (0.10, 0.25, 0.40)])
        result = permutation_importance(fitted, vx, y, n_repeats=3, random_state=SEED,
                                        scoring="average_precision", n_jobs=1)
        trial["importance"] = sorted([dict(feature=k, mean_ap_drop=float(v), sd=float(sd))
                                      for k, v, sd in zip(subset, result.importances_mean,
                                                        result.importances_std)],
                                     key=lambda z: -z["mean_ap_drop"])
        trials[tag], states[tag] = trial, state
        print(study, tag, trial["best"]["mode"], trial["validation"]["average_precision"], flush=True)
    winner = max(families(), key=lambda k: trials[k]["validation"]["average_precision"])
    report = dict(study=study, winner=winner, choices=trials, seed=SEED,
                  train=profile(train), validation=profile(val),
                  baseline_validation=metrics(y, old, base["threshold"]),
                  threshold_only_validation=metrics(y, old, old_cut),
                  trained_at=datetime.now(timezone.utc).isoformat(),
                  elapsed_seconds=round(time.perf_counter()-start, 3))
    state_data = encode(states)
    report["states_sha256"] = digest(state_data)
    (REPLAY / f"{study}-states.json").write_bytes(state_data)
    (REPLAY / f"{study}-selection.json").write_bytes(encode(report))
    print(winner, report["train"], report["validation"], report["elapsed_seconds"])


if __name__ == "__main__":
    if sys.argv[1:] not in (["szz"], ["snapshot"]):
        raise SystemExit("Choose szz or snapshot")
    select(sys.argv[1])
