"""Run fixed independent source questions against isolated BGE and generators."""
import ast
import asyncio
import hashlib
import json
import sys
import sysconfig
from time import perf_counter
from pathlib import Path
from benchmark import ROOT, store, Collector, WorkspaceRequest, checked_analysis, BGE
from advanced_eval import peak_mib
from local_models import launch, isolated_ports
from backend.app.assistant.provider import providers, generate
from backend.app.assistant.retrieval import retrieve, static_answer


def dataset(item):
    site = Path(sysconfig.get_path("purelib"))
    files = item.get("sources") or {p:(site/p).read_text(encoding="utf8") for p in item["files"]}
    collector = Collector()
    report = checked_analysis(WorkspaceRequest(files=[dict(path=k,source=v) for k,v in files.items()]),collector)
    parts = collector.finish(report)
    for p in parts:
        assert p["text"]=="\n".join(files[p["path"]].split("\n")[p["start"]-1:p["end"]])
    defs = {}
    for path,source in files.items():
        defs[Path(path).stem] = (path,1)
        for n in ast.parse(source).body:
            if isinstance(n,(ast.ClassDef,ast.FunctionDef)):
                defs[n.name]=(path,n.lineno)
                if isinstance(n,ast.ClassDef):
                    for f in n.body:
                        if isinstance(f,ast.FunctionDef):
                            defs[n.name+"."+f.name]=(path,f.lineno)
    return store.build(report,parts,BGE()),defs,hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()


async def run(baseline):
    if not baseline:
        from backend.app.assistant.router import route
    isolated_ports()
    raw = (ROOT/"tests/phase20.json").read_text(encoding="utf8")
    out = dict(dataset=hashlib.sha256(raw.encode()).hexdigest(),sources={},runs={})
    file = ROOT/"artifacts/evaluations"/("phase20-before.json" if baseline else "phase20-after.json")
    if baseline and (ROOT/"backend/app/assistant/router.py").exists():
        raise RuntimeError("Baseline requires the original Phase 19 modules. Use the locked records for comparison.")
    if file.exists():
        import tempfile
        with tempfile.NamedTemporaryFile(prefix="phase20-",suffix=".json",delete=False) as tmp:
            file = Path(tmp.name)
        print("Repeat output",file,flush=True)
    bge = launch("bge")
    try:
        await asyncio.sleep(5)
        tasks = []
        for project,item in json.loads(raw).items():
            index,defs,out["sources"][project]=dataset(item)
            for kind,q,symbols,ref in item["cases"]:
                tasks.append((project,index,kind,q,[defs[s] for s in symbols],ref))
        for name in (["small","coder"] if not baseline else ["coder"]):
            child = launch(name)
            try:
                model = providers()[name]
                for _ in range(40):
                    if await model.available():
                        break
                    await asyncio.sleep(1)
                rows = out["runs"][name]=[]
                for project,index,kind,q,targets,ref in tasks:
                    start = perf_counter()
                    result = retrieve(index,q)
                    search = perf_counter()-start
                    if baseline:
                        result["static"] = static_answer(index,q,result)
                    else:
                        route(index,q,result,5)
                    cards = [[p["path"],p["start"],p["end"]] for p in result["evidence"]]
                    answer = result.get("static") or ""
                    generated = not answer and result["status"]=="found"
                    if generated:
                        answer = "".join([s async for s in generate(model,q,result)])
                    rows.append(dict(project=project,kind=kind,q=q,ref=ref,targets=targets,
                                status=result["status"],cards=cards,generated=generated,answer=answer,
                                search_s=search,seconds=perf_counter()-start,peak_mib=peak_mib(child)))
                    file.write_text(json.dumps(out,indent=2),encoding="utf8")
                    print(name,len(rows),flush=True)
            finally:
                child.terminate()
                child.wait()
    finally:
        bge.terminate()
        bge.wait()


if __name__=="__main__":
    asyncio.run(run("--before" in sys.argv))
