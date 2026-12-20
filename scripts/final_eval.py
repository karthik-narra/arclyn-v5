"""Frozen mixed source evaluation with isolated, pinned local model processes."""
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from benchmark import ROOT, store, Collector, WorkspaceRequest, checked_analysis, Concepts, BGE, evaluate, loc
from advanced_eval import peak_mib
from local_models import launch, isolated_ports, PORTS, HASHES
from backend.app.main import app

@contextmanager
def running(name, results):
    start = perf_counter()
    child = launch(name)
    try:
        with httpx.Client(timeout=2,trust_env=False) as client:
            while child.poll() is None and perf_counter()-start < 90:
                try:
                    response = client.get(f"http://127.0.0.1:{PORTS[name]}/v1/models")
                    if response.is_success and name in {m["id"] for m in response.json()["data"]}:
                        break
                except httpx.HTTPError:
                    pass
                sleep(.25)
            else:
                raise RuntimeError(name + " startup failed")
        row = results["runtime"][name] = dict(start_ms=round((perf_counter()-start)*1000,2),sha256=HASHES[name])
        yield
        row["peak_working_set_mib"] = peak_mib(child)
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait()

def run():
    isolated_ports()
    data = json.loads((ROOT/"tests/final_cases.json").read_bytes())
    sources,cases = data["sources"],data["cases"]
    collector = Collector()
    report = checked_analysis(WorkspaceRequest(polyglot=True,files=[dict(path=k,source=v)
                               for k,v in sources.items()]),collector)
    parts = collector.finish(report)
    for p in parts:
        assert p["text"] == "\n".join(sources[p["path"]].split("\n")[p["start"]-1:p["end"]])
    assert all(x in {loc(p) for p in parts} for _,_,refs,_ in cases for x in refs)
    results = dict(runtime={},retrieval={},answers={},stream={},chunks=len(parts),cases=cases)
    with running("bge",results), TestClient(app,base_url="http://127.0.0.1") as api:
        for encoder in (Concepts(),BGE()):
            start = perf_counter()
            index = store.build(report,parts,encoder)
            stats = results["retrieval"][encoder.name] = dict(build_ms=round((perf_counter()-start)*1000,2))
            start=perf_counter()
            warm=store.build(report,parts,encoder,index)
            stats.update(reuse_ms=round((perf_counter()-start)*1000,2),reused=warm["reused"])
            for mode in ("keyword","semantic","hybrid"):
                stats[mode] = evaluate(index,mode,cases)
        headers={"X-Index-Key":store.save(index)}
        for model in ("small","coder"):
            with running(model,results):
                probe=api.get("/ai/capabilities?probe=true",headers=headers).raise_for_status().json()
                assert probe["models"][model]["available"] and probe["bge"]=="available"
                results["runtime"][model]["probe"]=probe
                rows=results["answers"][model]=[]
                for _,q,_,_ in cases:
                    api.delete("/ai/conversation",headers=headers).raise_for_status()
                    row=api.post("/ai/ask",headers=headers,json=dict(question=q,model=model)).raise_for_status().json()
                    for p in row["sources"]:
                        src=api.get("/ai/source/"+str(p["id"]),headers=headers).raise_for_status().json()
                        assert src["text"]=="\n".join(sources[p["path"]].split("\n")[p["start"]-1:p["end"]])
                    rows.append(row)
                with api.stream("POST","/ai/stream",headers=headers,json=dict(
                        question="Describe toUnits",routing="generative",model=model)) as r:
                    events=[json.loads(line)["event"] for line in r.raise_for_status().iter_lines()]
                    assert events[0]=="evidence" and events[-1]=="done" and "text" in events
                    results["stream"][model]=events
    return results

if __name__=="__main__":
    with TemporaryDirectory() as tmp,patch.object(store,"DIRECTORY",Path(tmp)):
        out=run()
        with (ROOT/"artifacts/evaluations/final-intelligence.json").open("x",encoding="utf8") as f:
            json.dump(out,f,indent=2)
