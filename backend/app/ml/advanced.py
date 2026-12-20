"""Development-only paired comparison. Never opens a holdout or writes a model."""
from .study import (STATIC, GRAPH, HISTORY, cohort, disjoint, profile, reference, score_rows, encode)
from .reliability import DOCS, measure
from .protocol import matrix, operating_point, fit, families
import json
from time import perf_counter
import numpy as np
from sklearn.model_selection import GroupKFold
from sklearn.metrics import roc_curve, precision_recall_curve, average_precision_score
from sklearn.linear_model import LogisticRegression


def study(target):
    original = cohort(target, False)
    rows = disjoint(original)
    train, val = ([r for r in rows if r["split"] == s] for s in ("train","validation"))
    frozen = json.loads((DOCS/f"{target}-selection.json").read_bytes())
    if (profile(train) != frozen["train"] or profile(val) != frozen["validation"]
            or max(r["at"] for r in train) >= min(r["at"] for r in val)):
        raise ValueError("Cohort drift")
    names = STATIC if target == "szz" else STATIC + GRAPH + HISTORY
    x,y,g = matrix(train,names)
    vx,vy,vg = matrix(val,names)
    if set(g) & set(vg):
        raise ValueError("Repository overlap")
    reports = {}

    def record(tag, scores, threshold, start, train_ms=None, **extra):
        elapsed = (perf_counter()-start)*1000
        m = measure(vy, scores, threshold)
        fpr,tpr,_ = roc_curve(vy,scores)
        precision,recall,_ = precision_recall_curve(vy,scores)
        reports[tag] = dict(m,specificity=1-m["fpr"],fit_ms=train_ms,inference_ms=elapsed,
                            roc=[fpr.tolist(),tpr.tolist()],pr=[recall.tolist(),precision.tolist()],**extra)

    start = perf_counter()
    record("majority",np.zeros(len(vy)),.5,start)
    start = perf_counter()
    lines = names.index("code_lines")
    size = np.nan_to_num(x[:,lines])
    scale = max(1,float(size.max()))
    record("size",np.clip(np.nan_to_num(vx[:,lines])/scale,0,1),
           operating_point(y,size/scale,.10),start)
    model = reference()
    start = perf_counter()
    record("v1",score_rows(model,val),model["threshold"],start)
    folds = list(GroupKFold(3).split(x,y,g))
    estimator = families()["logistic"][0]
    for label, modes in [("plain",["plain"]), ("selected",["select","balanced","plain"])]:
        start = perf_counter()
        trials = []
        for mode in modes:
            for c in ([1.] if label == "plain" else [.01,.1,1.]):
                config = dict(params={"C":c},mode=mode)
                oof = np.zeros(len(y))
                aps = []
                for a,b in folds:
                    clf,cols = fit(x[a],y[a],estimator,config)
                    oof[b] = clf.predict_proba(x[b][:,cols])[:,1]
                    aps.append(float(average_precision_score(y[b],oof[b])))
                trials.append((float(np.mean(aps)),config,oof))
        ap,config,oof = max(trials,key=lambda r:r[0])
        clf,cols = fit(x,y,estimator,config)
        sig = LogisticRegression().fit(oof[:,None],y)
        # Only accept monotone recalibration with a lower development OOF Brier score.
        calibrated = sig.predict_proba(oof[:,None])[:,1]
        use = bool(label=="selected" and sig.coef_[0,0]>0 and
                   np.mean((calibrated-y)**2)<np.mean((oof-y)**2))
        cut = operating_point(y,calibrated if use else oof,.10)
        train_ms = (perf_counter()-start)*1000
        start = perf_counter()
        p = clf.predict_proba(vx[:,cols])[:,1]
        if use:
            p = sig.predict_proba(p[:,None])[:,1]
        record(label,p,cut,start,train_ms,config=config,cv_ap=ap,calibrated=use,
               features=[names[i] for i in cols])
    return dict(train=profile(train),validation=profile(val),removed=len(original)-len(rows),
                train_prevalence=float(y.mean()),validation_prevalence=float(vy.mean()),models=reports)


if __name__ == "__main__":
    data = {name:study(name) for name in ("szz","snapshot")}
    (DOCS.parent/"artifacts/evaluations/advanced-ml.json").write_bytes(encode(data))
    for name,report in data.items():
        for tag,row in report["models"].items():
            print(name,tag,row["average_precision"],row["confusion"])
