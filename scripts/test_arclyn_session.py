"""Local acceptance driver. Temporary storage and injected faults affect this test process only."""
import os
import json
import tempfile
from pathlib import Path
import time
import subprocess
import sys
import threading
import socket

start=time.perf_counter()
import arclyn_session as desktop


def run():
    root=desktop.PROJECT
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as occupied:
        os.environ["CODEGRAPH_STORAGE"]=tmp
        import arclyn_runtime as runtime
        from backend.app.main import app
        from unittest.mock import patch
        occupied.bind(("127.0.0.1",0))
        occupied.listen()
        port=occupied.getsockname()[1]
        result={"freeBeforeMiB":runtime.available_mb()}
        print("Free memory",result,flush=True)
        # Observe the real browser handoff and replace the GUI with Playwright.
        opened=threading.Event()
        stop=threading.Event()
        def observe(url):
            result.update(url=url,startupMs=round((time.perf_counter()-start)*1000))
            opened.set()
        class Input:
            def readline(self):
                stop.wait()
                return "\n"
        url=None
        with patch.object(os,"startfile",observe,create=True), patch.object(sys,"stdin",Input()), \
                patch.object(sys,"argv",["arclyn_session.py","--port",str(port)]):
            owner=threading.Thread(target=desktop.main)
            owner.start()
            try:
                if not opened.wait(115):
                    raise RuntimeError("Desktop startup not ready")
                url=result["url"]
                pool=app.state.runtime
                assert int(url.split(":")[-1].strip("/"))!=port
                shared=[s.name for s in pool.services.values() if s.borrowed]
                result.update(shared=shared,ready=pool.snapshot()["ready"])
                then=time.perf_counter()
                duplicate=subprocess.run([sys.executable,"-B","scripts/arclyn_session.py","--port",str(port),"--no-browser"],
                    capture_output=True,text=True,timeout=100)
                result["duplicateMs"]=round(1000*(time.perf_counter()-then))
                assert duplicate.returncode==0 and url in duplicate.stdout,(duplicate.stdout,duplicate.stderr)
                print("Warm duplicate",result,flush=True)
                # Simulate one low-memory rejection, then restore the real guard.
                real=runtime.available_mb
                def memory():
                    if threading.current_thread().name=="arclyn-coder" and not result.get("lowMemorySimulated"):
                        result["lowMemorySimulated"]=True
                        return 1
                    return real()
                runtime.available_mb=memory
                with subprocess.Popen(["node","tests/arclyn-session.mjs",url,tmp]) as script:
                    deadline=time.monotonic()+260
                    while script.poll() is None:
                        if time.monotonic()>deadline:
                            script.terminate()
                            raise RuntimeError("Test timeout")
                        flag=Path(tmp)/"terminate"
                        if flag.exists() and not result.get("terminated"):
                            service=pool.services["coder"]
                            assert service.child and not service.borrowed
                            result["terminated"]="owned coder"
                            service.child.terminate()
                        time.sleep(.15)
                    assert script.returncode==0,script.returncode
                result["browser"]=json.loads((Path(tmp)/"browser.json").read_text())
                result["owned"]=[s.name for s in pool.services.values() if s.child]
                children=[s.child for s in pool.services.values() if s.child]
            finally:
                stop.set()
                owner.join(35)
                assert not owner.is_alive()
        assert all(p.poll() is not None for p in children)
        assert all(runtime.ready(runtime.PORTS[k],k) for k in shared)
        with socket.socket() as check:
            assert check.connect_ex(("127.0.0.1",int(url.split(":")[-1].strip("/"))))!=0
        result.pop("url")
        result.update(cleanShutdown=True,sharedPreserved=True)
        (root/"artifacts/evaluations/arclyn-browser-restart.json").write_text(json.dumps(result,indent=2))
        print(json.dumps(result,indent=2))


if __name__=="__main__":
    run()
