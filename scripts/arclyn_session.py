"""One console owns the app, health monitors and only the model processes it starts."""
import argparse
from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import threading
import time
import webbrowser

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PROJECT))
os.chdir(PROJECT)
HOST = "127.0.0.1"


@contextmanager
def session_file():
    DIRECTORY = Path(os.getenv("CODEGRAPH_STORAGE", PROJECT / ".codegraph"))
    DIRECTORY.mkdir(exist_ok=True,parents=True)
    path = DIRECTORY/"desktop-session.lock"
    with path.open("a+b") as f:
        if os.name=="nt":
            import msvcrt
            f.seek(0)
            try:
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
                owner=True
            except OSError:
                owner=False
        else:
            import fcntl
            try:
                fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
                owner=True
            except BlockingIOError:
                owner=False
        yield f,owner


def open_page(port, enabled):
    url=f"http://{HOST}:{port}/"
    print("Arclyn ready",url,flush=True)
    if enabled:
        try:
            if os.name=="nt":
                os.startfile(url)
            else:
                webbrowser.open(url)
        except OSError:
            print("Open the URL above in your browser.")


def reuse(f, enabled):
    from urllib.request import build_opener, ProxyHandler
    http=build_opener(ProxyHandler({}))
    print("Checking the existing session...")
    for _ in range(180):
        try:
            f.seek(1)
            port,marker=json.loads(f.read(300))
            with http.open(f"http://{HOST}:{int(port)}/ai/runtime",timeout=2) as r:
                info=json.load(r)
            if info.get("session")==marker and info.get("managed"):
                if info.get("ready"):
                    open_page(int(port),enabled)
                    return
                if any(x["state"]=="failed" for x in (info["models"]["small"],info["embedding_status"])):
                    raise RuntimeError(f"Existing session needs attention. Visit http://{HOST}:{port}/#assistant and retry.")
        except (ValueError,OSError,TypeError):
            pass
        time.sleep(.5)
    raise RuntimeError("Another session is still starting or unavailable. Check its console.")


def serve(f,args):
    import uvicorn
    from arclyn_runtime import Pool,get
    from http.client import HTTPConnection
    from backend.app.main import app
    from local_models import isolated_ports
    def frontend(port):
        connection=HTTPConnection(HOST,port,timeout=3)
        try:
            connection.request("GET","/")
            response=connection.getresponse()
            return response.status==200 and b"/ui/app.js" in response.read()
        finally:
            connection.close()
    with socket.socket() as listener:
        if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        for port in range(args.port,min(65536,args.port+20)):
            try:
                listener.bind((HOST,port))
                break
            except OSError:
                print("Occupied port",port,"left untouched.")
        else:
            raise RuntimeError("No available application port. Close another app or choose --port.")
        app.state.desktop_session=secrets.token_hex(12)
        f.seek(0)
        f.truncate()
        f.write(b" "+json.dumps([port,app.state.desktop_session]).encode())
        f.flush()
        isolated_ports()
        pool=Pool()
        app.state.runtime=pool
        server=uvicorn.Server(uvicorn.Config(app,host=HOST,port=port,proxy_headers=False,
            access_log=False,log_level="warning",timeout_graceful_shutdown=5))
        worker=threading.Thread(target=server.run,kwargs={"sockets":[listener]},daemon=True)
        try:
            pool.start()
            worker.start()
            print("Starting Arclyn. Press Enter or Ctrl+C here to stop this session.")
            done=threading.Event()
            def read_console():
                if sys.stdin.readline():
                    done.set()
            threading.Thread(target=read_console,daemon=True).start()
            announced=False
            warning=False
            while not done.wait(.25):
                if not worker.is_alive():
                    raise RuntimeError("Web server stopped unexpectedly.")
                if announced or not server.started:
                    continue
                snap=pool.snapshot()
                if not warning and "failed" in (snap["models"]["small"]["state"],snap["bge"]):
                    warning=True
                    print(f"Startup incomplete. Open http://{HOST}:{port}/#assistant to retry.")
                if snap["ready"]:
                    try:
                        if (get(port,"/health").get("status")=="ok" and
                            get(port,"/ai/runtime").get("session")==app.state.desktop_session and
                            get(port,"/ui/example.json").get("files") and
                            frontend(port)):
                            open_page(port,not args.no_browser)
                            announced=True
                    except (ValueError,OSError):
                        continue
        finally:
            server.should_exit=True
            if worker.is_alive():
                worker.join(7)
            pool.close()
            print("Arclyn stopped. Reused services were left running.",flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--port",type=int,default=8002)
    parser.add_argument("--no-browser",action="store_true")
    args=parser.parse_args()
    if not 1024<=args.port<=65535:
        parser.error("Choose an application port in 1024-65535")
    for pkg in ("uvicorn","fastapi","networkx","pathspec","httpx","tree_sitter"):
        if not importlib.util.find_spec(pkg):
            raise RuntimeError(f"Missing {pkg}. Restore the existing project environment.")
    with session_file() as (f,owner):
        if owner:
            serve(f,args)
        else:
            reuse(f,not args.no_browser)


if __name__=="__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped.")
    except (OSError,RuntimeError,ValueError,ImportError) as exc:
        sys.exit(f"Arclyn could not start. {exc}")
