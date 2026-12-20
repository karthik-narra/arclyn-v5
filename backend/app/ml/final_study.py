"""Predeclared 2025 corrective edits. Uses only development rows from the previous studies."""
from .study import STATIC, GRAPH, HISTORY, cohort, disjoint, profile, encode, reference, score_rows
from .protocol import fit, matrix, families, operating_point
from .reliability import DOCS, measure
from .evaluation import uncertainty
from .snapshots import snapshot
from . import cohorts
import json
import time
import numpy as np
from sklearn.model_selection import GroupKFold

PROJECTS = ("pallets/click","psf/black","pydantic/pydantic-settings","tqdm/tqdm","python-poetry/poetry")
CACHE = cohorts.ROOT/"datasets"/"phase21"
DEST = DOCS.parent/"artifacts/evaluations/final-ml.json"


def acquire():
    CACHE.mkdir(exist_ok=True)
    rows, metadata = [], {}
    old = cohorts.CACHE
    try:
        cohorts.CACHE = CACHE
        for slug in PROJECTS:
            cohorts.acquire_one(("fresh",2025,slug))
            folder = CACHE/slug.replace("/","--")
            if not folder.exists():
                metadata[slug] = {"status":"unavailable"}
                continue
            pins = json.loads((folder/".git"/"study.json").read_text())
            if len(set(pins.values())) != 3:
                metadata[slug] = {"status":"insufficient history"}
                continue
            data, meta = snapshot(folder,slug,2025,"fresh",study_pins={"fresh":{slug:pins}})
            metadata[slug] = meta
            rows.extend(data)
    finally:
        cohorts.CACHE = old
    return rows,metadata


def evaluate(train,tests,subset,name):
    x,y,g = matrix(train,subset)
    start = time.perf_counter()
    if name == "reference":
        model = reference()
        cut = model["threshold"]
    elif name == "majority":
        cut = .5
    elif name == "size":
        col = subset.index("code_lines")
        scale = max(1,x[:,col].max())
        cut = operating_point(y,x[:,col]/scale,.10)
    else:
        estimator = families()["logistic"][0]
        config = dict(params={"C":.01}, mode="plain")
        p = np.zeros(len(y))
        for a,b in GroupKFold(3).split(x,y,g):
            model,cols = fit(x[a],y[a],estimator,config)
            p[b] = model.predict_proba(x[b][:,cols])[:,1]
        cut = operating_point(y,p,.10)
        model,cols = fit(x,y,estimator,config)
    record = dict(fit_ms=(time.perf_counter()-start)*1000 if name in {"static","graph","history"} else None,
                  threshold=float(cut))
    for split,rows in tests.items():
        vx,vy,vg = matrix(rows,subset)
        start = time.perf_counter()
        if name=="reference":
            scores = score_rows(model,rows)
        elif name=="majority":
            scores = np.zeros(len(rows))
        elif name=="size":
            scores = np.clip(vx[:,col]/scale,0,1)
        else:
            scores = model.predict_proba(vx[:,cols])[:,1]
        elapsed = (time.perf_counter()-start)*1000
        def stats(mask):
            result = measure(vy[mask],scores[mask],cut)
            result["negatives"] = result["rows"]-result["positives"]
            if "fpr" in result:
                result["specificity"] = 1-result["fpr"]
            return result
        record[split] = dict(stats(np.ones(len(vy),dtype=bool)), inference_ms=elapsed,
                            by_project={r:stats(vg==r) for r in sorted(set(vg))})
        if len(set(vg))>1 and all(vy[vg==r].sum() for r in set(vg)):
            record[split].update(uncertainty(vy,scores,vg,173))
    return record


def run():
    if DEST.exists():
        raise FileExistsError("Closed study")
    data = {}
    for target in ("szz","snapshot"):
        original = cohort(target,False)
        rows = disjoint(original)
        train,val = ([r for r in rows if r["split"]==part] for part in ("train","validation"))
        frozen = json.loads((DOCS/f"{target}-selection.json").read_bytes())
        assert profile(train)==frozen["train"] and profile(val)==frozen["validation"]
        assert max(r["at"] for r in train)<min(r["at"] for r in val)
        tests = {"validation":val}
        out = data[target] = dict(removed=len(original)-len(rows),models={})
        specs = dict(majority=STATIC,size=STATIC,reference=STATIC,static=STATIC)
        if target=="snapshot":
            fresh,out["acquisition"] = acquire()
            clean = disjoint(fresh,rows)
            out["fresh_duplicates"] = len(fresh)-len(clean)
            if clean:
                tests["fresh"] = clean
            specs.update(graph=STATIC+GRAPH,history=STATIC+GRAPH+HISTORY)
        out["splits"] = {}
        for split,block in dict(train=train,**tests).items():
            cols = list(specs.values())[-1]
            values = matrix(block,cols)[0]
            out["splits"][split] = dict(profile(block),missing={k:int(np.isnan(values[:,i]).sum()) for i,k in enumerate(cols)})
        for name,cols in specs.items():
            out["models"][name] = evaluate(train,tests,cols,name)
    DEST.write_bytes(encode(data))


if __name__=="__main__":
    run()
