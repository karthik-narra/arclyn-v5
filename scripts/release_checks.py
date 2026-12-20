"""Reproducible release probes. Temporary local storage, no imported repository code."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from statistics import median
from scale import sample, ROOT, TestClient, app, store

def checks():
    data={"scale":[sample(n) for n in (8,60,200)]}
    with TestClient(app,base_url="http://localhost") as api:
        payload=dict(files=[dict(path=f"unit{i}.py",source=f"def work_{i}(): return {i}") for i in range(200)])
        def create():
            return api.post("/ai/index",json=payload).raise_for_status().json()["key"]
        previous=create()
        payload["files"][0]["source"]="def work_0(): return -1"
        headers={"X-Previous-Key":previous,"X-Index-Key":create()}
        data["api_median_ms"]={}
        for path in ("/health","/ai/compare","/ai/reports/complete?format=zip","/ai/capabilities"):
            times=[]
            for _ in range(3):
                t=perf_counter()
                r=api.get(path,headers=headers).raise_for_status()
                times.append((perf_counter()-t)*1000)
                if path=="/ai/compare":
                    assert r.json()["files"]["modified"]==["unit0.py"]
            data["api_median_ms"][path]=round(median(times),3)
        t=perf_counter()
        response=api.post("/workspace",json=dict(repository_url="https://github.com/pallets/markupsafe",ref="4e111271b1494995708a9e878a10829b5e10c7ba",polyglot=True))
        github=data["github"]=dict(ms=round((perf_counter()-t)*1000,2),status=response.status_code)
        if response.is_success:
            obj=response.json()
            github.update(failures=[dict(path=f["path"],error=f["error"]) for f in obj["files"] if f["status"]=="failed"])
            github.update(commit=obj["repository"]["commit_sha"],languages=obj["languages"],metrics=obj["metrics"],duration_ms=obj["duration_ms"])
        else:
            github.update(detail=response.json().get("detail"))
    return data

if __name__=="__main__":
    with TemporaryDirectory() as temp,patch.object(store,"DIRECTORY",Path(temp)):
        data=checks()
        print(data)
        (ROOT/"artifacts/evaluations/final-scale.json").write_text(json.dumps(data,indent=2),encoding="utf8")
        (ROOT/"artifacts/evaluations/backend-openapi.json").write_text(json.dumps(app.openapi(),indent=2),encoding="utf8")
