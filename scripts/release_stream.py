"""Check NDJSON over a real loopback socket. Only owns a temporary database and model."""
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter, sleep
from unittest.mock import patch

import httpx
import uvicorn
from final_eval import ROOT, isolated_ports, running, store, app

def run():
    isolated_ports()
    result={"runtime":{}}
    with running("small",result), socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        config=uvicorn.Config(app,access_log=False,log_level="error",proxy_headers=False)
        server=uvicorn.Server(config)
        worker=Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
        worker.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                sleep(.1)
            with httpx.Client(base_url=f"http://127.0.0.1:{sock.getsockname()[1]}",timeout=80,trust_env=False) as c:
                res=c.post("/ai/index",json=dict(files=[dict(path="curve.py",source="def squared(value): return value ** 2")]))
                c.headers["X-Index-Key"]=res.raise_for_status().json()["key"]
                probe=c.get("/ai/capabilities?probe=true").raise_for_status().json()
                assert probe["models"]["small"]["available"]
                result["probe_ms"]=probe["elapsed_ms"]
                request=dict(question="Explain how squared transforms its input.",model="small",routing="generative")
                with c.stream("POST","/ai/stream",json=request) as response:
                    event=json.loads(next(response.raise_for_status().iter_lines()))
                    assert event["event"]=="evidence" and event["metadata"]["verification"]=="unverified"
                sleep(2)
                assert c.get("/ai/conversation").json()==[]
                times=[]
                start=perf_counter()
                with c.stream("POST","/ai/stream",json=request) as response:
                    for line in response.raise_for_status().iter_lines():
                        item=json.loads(line)
                        times.append([item["event"],round((perf_counter()-start)*1000,2)])
                assert times[-1][0]=="done" and any(e=="text" for e,_ in times)
                assert len(c.get("/ai/conversation").json())==1
                result.update(disconnected_after="evidence",turns_after_retry=1,events_ms=times)
        finally:
            server.should_exit=True
            worker.join(15)
    return result

if __name__=="__main__":
    with TemporaryDirectory() as tmp,patch.object(store,"DIRECTORY",Path(tmp)):
        data=run()
        print(data)
        (ROOT/"artifacts/evaluations/final-stream.json").write_text(json.dumps(data,indent=2),encoding="utf8")
