"""Fresh source benchmark. No imports from the files being indexed."""
import ast
import asyncio
import ctypes
import hashlib
import json
import sysconfig
import sys
from time import perf_counter
from pathlib import Path
from benchmark import ROOT, store, Collector, WorkspaceRequest, checked_analysis, Concepts, BGE, evaluate, retrieve, loc
from local_models import launch, isolated_ports
from backend.app.assistant.provider import providers, generate

CASES = [
    ("colorama/initialise.py","init","When does init raise ValueError?", "wrap=False and any of autoreset, convert or strip true"),
    ("colorama/initialise.py","deinit","What does deinit restore?", "Original stdout and stderr when individually non-None"),
    ("colorama/initialise.py","colorama_text","How does colorama_text clean up after the block?", "Calls deinit in finally"),
    ("colorama/initialise.py","just_fix_windows_console","When will just_fix_windows_console exit early?", "Non-Windows, already fixed, or either stream already wrapped"),
    ("colorama/ansi.py","clear_screen","What is the default mode for clearing the screen?", "2"),
    ("colorama/ansi.py","set_title","How is the terminal title escape sequence assembled?", "OSC + '2;' + title + BEL"),
    ("packaging/utils.py","parse_sdist_filename","Which suffixes does parse_sdist_filename accept?", ".tar.gz and .zip"),
    ("packaging/utils.py","parse_wheel_filename","What does parse_wheel_filename return?", "name, version, build, tags"),
    ("packaging/utils.py","is_normalized_name","How does is_normalized_name check a name?", "Full regex match is not None"),
    ("colorama/ansi.py","code_to_chars","How does code_to_chars turn an integer into a sequence?", "CSI + str(code) + 'm'"),
]
ABSENT = ["Where is oauth_redirect.py?", "Explain kubernetes_autoscaler"]

def fixture():
    site = Path(sysconfig.get_path("purelib"))
    sources = {path:(site/path).read_text(encoding="utf8") for path, *_ in CASES}
    capture = Collector()
    report = checked_analysis(WorkspaceRequest(files=[dict(path=k,source=v) for k,v in sources.items()]),capture)
    parts = capture.finish(report)
    cases = []
    for path,name,question,answer in CASES:
        fn, = [n for n in ast.parse(sources[path]).body if isinstance(n,ast.FunctionDef) and n.name==name]
        expected = [loc(p) for p in parts if p["path"]==path and p["symbol"]==name and fn.lineno<=p["start"]<=fn.end_lineno]
        assert expected and expected[0] == f"{path}:{fn.lineno}"
        cases.append(("source",question,expected,answer))
    cases.extend(("insufficient",q,[],"absent") for q in ABSENT)
    return report, parts, cases, {p:hashlib.sha256(s.encode()).hexdigest() for p,s in sources.items()}


def peak_mib(process):
    counters = (ctypes.c_size_t * 10)()
    if ctypes.windll.kernel32.K32GetProcessMemoryInfo(ctypes.c_void_p(int(process._handle)),ctypes.byref(counters),ctypes.sizeof(counters)):
        return round(counters[1 if ctypes.sizeof(ctypes.c_void_p)==8 else 2]/1048576,2)


async def run():
    isolated_ports()
    report,parts,cases,hashes = fixture()
    probe = "--probe" in sys.argv
    if probe:
        cases = cases[:1]
    output = dict(sources=hashes, cases=cases, retrieval={}, generations={})
    def save():
        name = "isolated-probe.json" if probe else "advanced-repeat.json"
        (ROOT/"artifacts/evaluations"/name).write_text(json.dumps(output,indent=2),encoding="utf8")
    bge = launch("bge")
    try:
        await asyncio.sleep(5)
        if bge.poll() is not None:
            raise RuntimeError("BGE failed")
        for encoder in (Concepts(),BGE()):
            start = perf_counter()
            index = store.build(report,parts,encoder)
            stats = dict(build_ms=(perf_counter()-start)*1000,index_bytes=len(json.dumps(index).encode()),parts=len(parts))
            for mode in ("keyword","semantic","hybrid"):
                stats[mode] = evaluate(index,mode,cases)
            output["retrieval"][encoder.name] = stats
            print(encoder.name,stats["hybrid"]["mean"],flush=True)
            save()
        output["bge_peak_mib"] = peak_mib(bge)
        for name in ("small","coder"):
            child = launch(name)
            try:
                model = providers()[name]
                for _ in range(40):
                    if await model.available() and child.poll() is None:
                        break
                    await asyncio.sleep(1)
                else:
                    raise RuntimeError(name)
                rows = output["generations"][name] = []
                for _,question,expected,reference in cases:
                    start = perf_counter()
                    result = retrieve(index,question)
                    row = dict(question=question,reference=reference,status=result["status"],
                               sources=[loc(p) for p in result["evidence"]])
                    class Timed:
                        def stream(self,q,r):
                            return model.stream(q,r,row)
                    row["answer"] = "".join([t async for t in generate(Timed(),question,result)])
                    row.update(seconds=perf_counter()-start,peak_mib=peak_mib(child))
                    rows.append(row)
                    save()
            finally:
                if child.poll() is None:
                    child.terminate()
                child.wait()
    finally:
        if bge.poll() is None:
            bge.terminate()
        bge.wait()


if __name__ == "__main__":
    asyncio.run(run())
