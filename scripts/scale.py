"""Synthetic local scale probes. No untrusted code runs."""
from benchmark import ROOT, store, Collector, Concepts, retrieve, WorkspaceRequest
from backend.app import workspace
from backend.app.main import app
from fastapi.testclient import TestClient
from unittest.mock import patch
import json
from statistics import median
from time import perf_counter
import tracemalloc
from tempfile import TemporaryDirectory
from pathlib import Path


def sample(n):
    data = dict(files=[dict(path=f"part{i}.py",source=(
        (f"from part{i-1} import step_{i-1}\n" if i else "") +
        f"def step_{i}(value):\n    return "+(f"step_{i-1}(value)" if i else "value")+" + 1\n"))
        for i in range(n)])
    row = dict(files=n)
    def timed(key,fn,*a):
        start = perf_counter()
        value = fn(*a)
        row[key] = round((perf_counter()-start)*1000,3)
        return value
    def wrap(name):
        fn = getattr(workspace,name)
        return patch.object(workspace,name,lambda *args: timed(name+"_ms",fn,*args))
    capture = Collector()
    request = WorkspaceRequest(**data)
    with wrap("ingest"),wrap("build_knowledge_graph"):
        report = timed("analysis_ms",workspace.checked_analysis,request,capture)
    parts = capture.finish(report)
    index = timed("vector_ms",store.build,report,parts,Concepts())
    key = timed("save_ms",store.save,index)
    row.update(nodes=len(index["nodes"]),parts=len(parts),bytes=len(json.dumps(index).encode()))
    client = TestClient(app,base_url="http://localhost")
    headers = {"X-Index-Key":key}
    question = "What changes if I change step_0?"
    for metric,fn in [("search_ms",lambda:retrieve(index,question)),
                      ("api_ms",lambda:client.post("/ai/search",json={"question":question},headers=headers).raise_for_status())]:
        times = []
        for _ in range(5):
            timed(metric,fn)
            times.append(row[metric])
        row[metric] = median(times)
    tracemalloc.start()
    store.get(key)
    row["load_peak_python_bytes"] = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return row


if __name__=="__main__":
    with TemporaryDirectory() as tmp,patch.object(store,"DIRECTORY",Path(tmp)):
        rows = [sample(n) for n in (8,60,200)]
        print(rows)
        (ROOT/"artifacts/evaluations/scale-after.json").write_text(json.dumps(rows,indent=2), encoding="utf8")
