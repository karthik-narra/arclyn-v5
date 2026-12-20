"""Static-only family sensitivity on development data. Never opens test labels."""
from time import perf_counter
import json
import numpy as np
from sklearn.model_selection import GroupKFold
from sklearn.tree import DecisionTreeClassifier
from benchmark import ROOT
from backend.app.ml.study import STATIC,GRAPH,HISTORY,cohort,disjoint,profile
from backend.app.ml.protocol import matrix,fit,families,operating_point,SEED
from backend.app.ml.reliability import measure

def compare(target):
    rows=disjoint(cohort(target,False))
    sets={s:[r for r in rows if r["split"]==s] for s in ("train","validation")}
    frozen=json.loads((ROOT/"artifacts/evaluations/final-ml.json").read_bytes())[target]["splits"]
    summary={"models":{},"distributions":{}}
    for s,block in sets.items():
        assert profile(block)["sha256"]==frozen[s]["sha256"]
        columns=STATIC+(GRAPH+HISTORY if target=="snapshot" else ())
        array=matrix(block,columns)[0]
        summary["distributions"][s]={col:np.nanpercentile(array[:,i],[0,25,50,75,100]).tolist()
                                      for i,col in enumerate(columns) if np.isfinite(array[:,i]).any()}
    x,y,g=matrix(sets["train"],STATIC)
    vx,vy,_=matrix(sets["validation"],STATIC)
    estimators={k:(v[0],{p:opts[0] for p,opts in v[1].items()}) for k,v in families().items()}
    estimators["logistic"][1]["C"]=.01
    estimators["tree"]=(DecisionTreeClassifier(random_state=SEED),dict(max_depth=4,min_samples_leaf=5))
    for name,(estimator,params) in estimators.items():
        start=perf_counter()
        oof=np.zeros(len(y))
        for a,b in GroupKFold(3).split(x,y,g):
            model,cols=fit(x[a],y[a],estimator,dict(params=params,mode="plain"))
            oof[b]=model.predict_proba(x[b][:,cols])[:,1]
        cut=operating_point(y,oof,.10)
        model,cols=fit(x,y,estimator,dict(params=params,mode="plain"))
        elapsed=(perf_counter()-start)*1000
        start=perf_counter()
        scores=model.predict_proba(vx[:,cols])[:,1]
        infer=(perf_counter()-start)*1000
        details=summary["models"][name]=dict(params=params,fit_ms=elapsed,threshold=float(cut),
            train_oof=measure(y,oof,cut),validation=dict(measure(vy,scores,cut),inference_ms=infer))
        fitted=model.named_steps["model"]
        weights=fitted.coef_[0] if hasattr(fitted,"coef_") else fitted.feature_importances_
        details["weights"]=dict(zip(STATIC,map(float,weights),strict=True))
    return summary

if __name__=="__main__":
    data={k:compare(k) for k in ("szz","snapshot")}
    (ROOT/"artifacts/evaluations/final-development.json").write_text(json.dumps(dict(seed=SEED,**data),indent=2,allow_nan=False),encoding="utf8")
