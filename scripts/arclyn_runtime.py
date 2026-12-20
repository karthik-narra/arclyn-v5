"""Session-scoped supervision for the three pinned, local model aliases."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import threading
import time
from http.client import HTTPConnection, HTTPException

from arclyn_local import available_mb
from arclyn_windows import Job, listeners
from local_models import ROOT, PORTS, launch, verify_weights
from backend.app.assistant.provider import in_use

EXE = ROOT / "runtime/llama-server.exe"
FIELDS = {"small": "SMALL", "bge": "EMBED", "coder": "CODER"}
BACKOFF = (1, 3, 8)


def get(port, path, timeout=1.2):
    client=HTTPConnection("127.0.0.1",port,timeout=timeout)
    try:
        client.request("GET",path)
        response=client.getresponse()
        if response.status != 200:
            raise OSError(f"Health request returned {response.status}")
        return json.loads(response.read(1_000_000))
    except HTTPException as exc:
        raise OSError("Interrupted local response") from exc
    finally:
        client.close()


def ready(port, alias):
    try:
        return (get(port, "/health").get("status") == "ok" and
                any(row["id"] == alias for row in get(port, "/v1/models")["data"]))
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        return False


def find_existing():
    matches = {}
    for port, pid in listeners(EXE):
        try:
            props = get(port, "/props")
            name = props.get("model_alias")
            if (name in PORTS and Path(props["model_path"]).resolve() == (ROOT / (name+".gguf")).resolve()
                    and ready(port, name)):
                matches[name] = (port, pid)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return matches


def memory_check(alias, mb):
    # Leave headroom for the browser, backend and generation buffers.
    minimum = (ROOT / (alias+".gguf")).stat().st_size // 1048576 + 256
    if mb is not None and mb < minimum:
        raise RuntimeError(f"Low memory ({mb} MiB available, need {minimum} MiB). Close unused apps and retry.")


def now():
    return datetime.now(timezone.utc).isoformat()


class Service:
    def __init__(self, pool, name, existing):
        self.pool, self.name = pool, name
        self.child = None
        self.borrowed = existing
        self.wanted = name != "coder" or bool(existing)
        self.state = "starting" if self.wanted else "unavailable"
        self.note = "" if self.wanted else "Select Qwen 1.5B to load it."
        self.checked = None
        self.last_observation=0.0
        self.attempts = 0
        self.ticket = threading.Event()
        self.lock = threading.RLock()
        self.thread = threading.Thread(target=self.watch, daemon=True, name="arclyn-"+name)

    def change(self, state, note=""):
        with self.lock:
            if (self.state, self.note) != (state, note):
                print(self.name, state, note, flush=True)
            self.state, self.note, self.checked = state, note, now()
            self.last_observation=time.monotonic()

    def status(self):
        with self.lock:
            state = self.state
            if state in ("available","busy") and time.monotonic()-self.last_observation>10:
                state="recovering"
            if state == "available" and in_use(self.name):
                state = "busy"
            return dict(model=self.name, state=state, available=state in ("available","busy"),
                        checked_at=self.checked, detail=self.note, retries=self.attempts)

    def request(self):
        with self.lock:
            if not self.wanted or self.state == "failed":
                self.wanted = True
                self.attempts = 0
                self.change("starting")
                self.ticket.set()

    def stop_child(self):
        child = self.child
        if child and child.poll() is None:
            child.terminate()
            child.wait(timeout=8)
        self.child = None

    def load(self):
        alias = self.name
        with self.pool.load_lock:
            if self.pool.stop.is_set():
                return
            if not EXE.is_file() or not (ROOT/(alias+".gguf")).is_file():
                raise RuntimeError("Missing pinned runtime or weights. Restore the local files and retry.")
            if self.borrowed and not self.borrowed_alive():
                self.borrowed = None
            if self.borrowed:
                verify_weights(alias)
                if not self.borrowed_alive():
                    raise OSError("Existing service stopped")
            else:
                port = PORTS[alias]
                with socket.socket() as test:
                    try:
                        test.bind(("127.0.0.1",port))
                    except OSError:
                        raise RuntimeError(f"Port {port} is in use. Close its owner or restart Arclyn.") from None
                memory_check(alias, available_mb())
                self.child = launch(alias)
                self.pool.job.add(self.child)
            deadline = time.monotonic()+75
            while not self.pool.stop.is_set():
                if self.child and self.child.poll() is not None:
                    raise OSError(f"Model exited with code {self.child.returncode}")
                if ready(PORTS[alias],alias):
                    self.change("available")
                    return
                if time.monotonic() >= deadline:
                    raise OSError("Timed out waiting for model health and alias")
                self.pool.stop.wait(.25)

    def borrowed_alive(self):
        return self.borrowed in set(listeners(EXE))

    def supervise(self):
        self.load()
        misses = 0
        while not self.pool.stop.wait(2):
            if self.child and self.child.poll() is not None:
                raise OSError(f"Process stopped with code {self.child.returncode}")
            if self.borrowed and not self.borrowed_alive():
                self.borrowed = None
                raise OSError("Shared process stopped")
            if self.name == "coder" and self.child and self.pool.idle() and not in_use(self.name):
                with self.lock:
                    if self.pool.idle():
                        self.stop_child()
                        self.wanted = False
                        self.change("unavailable","Select Qwen 1.5B to load it.")
                        return
            if ready(PORTS[self.name],self.name):
                misses = 0
                self.change("available")
            elif in_use(self.name):
                self.change("busy","Processing a request.")
            else:
                misses += 1
                self.change("recovering","Waiting for a confirmed health response.")
                if misses >= 4:
                    raise OSError("Four consecutive health checks failed")

    def watch(self):
        while not self.pool.stop.is_set():
            if not self.wanted or self.state=="failed":
                self.ticket.wait(.5)
                self.ticket.clear()
                continue
            try:
                self.supervise()
            except (RuntimeError,ValueError,OSError) as exc:
                self.stop_child()
                if isinstance(exc,OSError) and self.attempts<len(BACKOFF):
                    delay=BACKOFF[self.attempts]
                    self.attempts+=1
                    self.change("recovering",f"{exc}. Retry {self.attempts} in {delay}s.")
                    self.pool.stop.wait(delay)
                else:
                    self.change("failed",str(exc)+" Check local files, memory and ports, then retry.")


class Pool:
    def __init__(self, reuse=True):
        self.job=Job()
        self.stop=threading.Event()
        self.load_lock=threading.Lock()
        self.release_after=None
        existing=find_existing() if reuse else {}
        for name,(port,_) in existing.items():
            PORTS[name]=port
            print("Reusing",name,port,flush=True)
        for name,field in FIELDS.items():
            os.environ["CODEGRAPH_"+field+"_PORT"]=str(PORTS[name])
        self.services={name:Service(self,name,existing.get(name)) for name in ("small","bge","coder")}

    def start(self):
        for service in self.services.values():
            service.thread.start()

    def idle(self):
        return self.release_after is not None and time.monotonic()>self.release_after

    def select(self,alias):
        if alias in ("small","coder"):
            self.release_after=time.monotonic()+90 if alias=="small" else None
        self.services[alias].request()

    def snapshot(self):
        rows={name:s.status() for name,s in self.services.items()}
        bge=rows.pop("bge")
        rows["ollama"]=dict(model="ollama",state="not checked",available=False)
        return dict(managed=True,models=rows,bge=bge["state"],embedding_status=bge,api="available",
                    checked_at=now(),ready=all(s.status()["available"] for n,s in self.services.items() if n!="coder"))

    def close(self):
        self.stop.set()
        for s in self.services.values():
            s.ticket.set()
        for s in self.services.values():
            if s.thread.is_alive():
                s.thread.join(10)
            s.stop_child()
        self.job.close()
