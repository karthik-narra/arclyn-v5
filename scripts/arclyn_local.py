"""Console supervisor for the loopback application. Own only children we started."""
import argparse
import ctypes
import importlib.util
import json
import os
import socket
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler
from local_models import ROOT, PORTS, launch, isolated_ports

PROFILES = dict(core=[], lightweight=[], small=["small"], bgesmall=["bge","small"],
                coder=["coder"], bge=["bge"])
http = build_opener(ProxyHandler({}))


def available_mb():
    if os.name=="nt":
        fields=(ctypes.c_ulonglong*8)()
        fields[0]=ctypes.sizeof(fields)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(fields)):
            return fields[2]//1048576
    return None


def ready(port, name, child):
    for _ in range(90):
        if child.poll() is not None:
            raise RuntimeError(f"{name} exited during startup. Check dependencies and free memory.")
        try:
            path="/health" if name=="Arclyn" else "/v1/models"
            with http.open(f"http://127.0.0.1:{port}"+path, timeout=2) as r:
                data=json.load(r)
                if name=="Arclyn" and data.get("status")=="ok" or any(m["id"]==name for m in data.get("data",[])):
                    print(name,"ready",port,flush=True)
                    return
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(.5)
    raise RuntimeError(f"{name} readiness timeout")


def run():
    parser=argparse.ArgumentParser()
    parser.add_argument("--profile",type=str.lower,choices=[*PROFILES,"custom"],required=True)
    parser.add_argument("--port",type=int,default=8002)
    parser.add_argument("--models",choices=PORTS,nargs="+",default=[])
    parser.add_argument("--check",action="store_true")
    parser.add_argument("--isolated",action="store_true",help="Allocate private model ports for this app")
    args=parser.parse_args()
    if args.isolated:
        isolated_ports()
    if bool(args.models)!=(args.profile=="custom"):
        parser.error("Use --models only with --profile Custom and select at least one alias.")
    models=PROFILES.get(args.profile,list(dict.fromkeys(args.models)))
    if "small" in models and "coder" in models:
        parser.error("Choose one generator at a time on this workstation.")
    for pkg in ("uvicorn","fastapi","networkx","pathspec","httpx","tree_sitter"):
        if not importlib.util.find_spec(pkg):
            raise RuntimeError("Missing dependency "+pkg+". Install requirements.txt and requirements-languages.txt.")
    for alias in models:
        if not (ROOT/(alias+".gguf")).is_file() or not (ROOT/"runtime/llama-server.exe").is_file():
            raise RuntimeError("Missing local runtime or weights for "+alias+". No downloads attempted.")
        os.environ["CODEGRAPH_"+("EMBED" if alias=="bge" else alias.upper())+"_PORT"]=str(PORTS[alias])
    for port in [args.port]+[PORTS[a] for a in models]:
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1",port))
            except OSError:
                raise RuntimeError(f"Port {port} already occupied. Reuse the running service or stop it from its original console.") from None
    if args.port in [PORTS[a] for a in models]:
        raise RuntimeError("Application port conflicts with a model.")
    mb=available_mb()
    print("Profile",args.profile,"- available memory",mb,"MiB",flush=True)
    if models and mb and mb<sum((ROOT/(a+".gguf")).stat().st_size for a in models)//1048576+200:
        raise RuntimeError("Low free memory. Close other applications or use Lightweight.")
    children={}
    try:
        for alias in models:
            print("Checking pinned weights and loading",alias,flush=True)
            children[alias]=launch(alias)
            ready(PORTS[alias],alias,children[alias])
        children["Arclyn"]=subprocess.Popen([sys.executable,"-B","-m","uvicorn","backend.app.main:app",
            "--host","127.0.0.1","--port",str(args.port),"--no-access-log","--no-proxy-headers"])
        ready(args.port,"Arclyn",children["Arclyn"])
        print(f"http://127.0.0.1:{args.port} - Ctrl+C stops this session",flush=True)
        if not args.check:
            while True:
                for name,child in children.items():
                    if child.poll() is not None:
                        raise RuntimeError(name+" stopped. Check memory, then restart this profile.")
                time.sleep(1)
    except KeyboardInterrupt:
        print("Stopping Arclyn")
    finally:
        for child in reversed(list(children.values())):
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=10)


if __name__=="__main__":
    try:
        run()
    except (RuntimeError, ValueError, OSError) as error:
        sys.exit(str(error))
