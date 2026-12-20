"""Exercise recovery with a private BGE test process. Do not touch external sessions."""
import time
start=time.perf_counter()
import json
import os
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
import arclyn_session as desktop


def until(check,seconds=90):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if check():
            return
        time.sleep(.1)
    raise RuntimeError("Condition timed out")


def run():
    cold = "--cold" in sys.argv
    warm = "--warm" in sys.argv and not cold
    with tempfile.TemporaryDirectory() as temp:
        os.environ["CODEGRAPH_STORAGE"]=temp
        import arclyn_runtime as runtime
        from backend.app.main import app
        from urllib.request import build_opener,ProxyHandler,Request
        from backend.app.assistant.vectors import BGE
        from backend.app.assistant.provider import in_use
        find=runtime.find_existing
        def reuse():
            found=find()
            # Isolate only this test's small embedding worker for termination.
            if not warm:
                found.pop("bge",None)
            return {} if cold else found
        opened,stop=threading.Event(),threading.Event()
        report={"coldWorkers":cold}
        def observe(port,enabled):
            report["url"]=f"http://127.0.0.1:{port}/"
            report["startupMs"]=round(1000*(time.perf_counter()-start))
            opened.set()
        class Input:
            def readline(self):
                stop.wait()
                return "\n"
        with patch.object(runtime,"find_existing",reuse),patch.object(desktop,"open_page",observe), \
                patch.object(sys,"stdin",Input()),patch.object(sys,"argv",["arclyn_session.py","--no-browser"]):
            owner=threading.Thread(target=desktop.main)
            owner.start()
            try:
                if not opened.wait(140):
                    raise RuntimeError("Readiness failed")
                pool=app.state.runtime
                base=report.pop("url")
                then=time.perf_counter()
                dupe=subprocess.run([sys.executable,"-B","scripts/arclyn_session.py","--no-browser"],
                    capture_output=True,text=True,timeout=100)
                assert base in dupe.stdout and dupe.returncode==0,dupe.stderr
                report["duplicateMs"]=round(1000*(time.perf_counter()-then))
                print("Desktop timing",report,flush=True)
                report["shared"]=[k for k,v in pool.services.items() if v.borrowed]
                if not warm:
                    bge=pool.services["bge"]
                    child=bge.child
                    assert child and not bge.borrowed and child.poll() is None
                    vector=BGE().encode(["static graph"])
                    before=time.perf_counter()
                    child.terminate()
                    until(lambda:bge.attempts==1 and bge.status()["available"] and bge.child is not child)
                    report["recoveredMs"]=round(1000*(time.perf_counter()-before))
                    assert child.poll() is not None
                    assert len(vector[0])==len(BGE().encode(["static graph"])[0])==384
                    report["recoveredEmbedding"]=True
                    print("Re-established vectors",report,flush=True)
                http=build_opener(ProxyHandler({}))
                def call(path,data=None):
                    req=Request(base+"ai/"+path,data=json.dumps(data).encode() if data is not None else None,
                        headers={"Content-Type":"application/json","Origin":base[:-1],"X-Arclyn-Intent":"select"})
                    with http.open(req,timeout=120) as r:
                        return json.loads(r.read().splitlines()[-1])
                def generate(alias):
                    with ThreadPoolExecutor(1) as executor:
                        future=executor.submit(call,"general",dict(question="Write a Python function to add two numbers.",model=alias))
                        until(lambda:in_use(alias) or future.done())
                        observed=call("runtime")["models"][alias]["state"]
                        t=future.result()
                        assert t["event"]=="done" and t["metadata"]["generation_model"]==alias
                        report[alias]=dict(ms=t["metadata"]["total_ms"],during=observed,addition="return a + b" in t["answer"])
                if not warm:
                    generate("small")
                report["availableMiB"]=runtime.available_mb()
                then=time.perf_counter()
                call("runtime/coder",{})
                coder=pool.services["coder"]
                until(lambda:coder.status()["state"] in ("available","failed"))
                if coder.status()["available"]:
                    report["loadCoderMs"]=round(1000*(time.perf_counter()-then))
                    generate("coder")
                    call("runtime/small",{})
                    assert pool.services["small"].status()["available"]
                    report["smallAfterSwitch"]=True
                else:
                    report["coderFailure"]=coder.note
                managed=[s.child for s in pool.services.values() if s.child]
            finally:
                stop.set()
                owner.join(40)
                assert not owner.is_alive()
        assert all(p.poll() is not None for p in managed)
        report["cleanShutdown"]=True
        print(report)
        (desktop.PROJECT/"artifacts/evaluations"/("arclyn-cold-results.json" if cold else "arclyn-warm-results.json" if warm else "arclyn-recovery-results.json")).write_text(json.dumps(report,indent=2))


if __name__=="__main__":
    run()
