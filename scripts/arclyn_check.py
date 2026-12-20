"""Run the UI against a disposable local index and optional pinned inference."""
import os, sys, tempfile, subprocess, socket, time, urllib.request
from pathlib import Path
from local_models import isolated_ports, launch, PORTS
os.chdir(Path(__file__).resolve().parents[1])
isolated_ports()
children=[]
with tempfile.TemporaryDirectory() as tmp:
    try:
        os.environ.update(CODEGRAPH_STORAGE=tmp, CODEGRAPH_OLLAMA_PORT="17998")
        for name in sys.argv[1:]:
            children.append(launch(name))
            for _ in range(90):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{PORTS[name]}/health",timeout=2):
                        break
                except OSError:
                    time.sleep(1)
            else:
                raise RuntimeError(name+" startup failed")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=str(sock.getsockname()[1])
        children.append(subprocess.Popen([sys.executable,"-B","-m","uvicorn","backend.app.main:app","--port",port,"--no-access-log"]))
        for _ in range(60):
            try:
                with urllib.request.urlopen("http://127.0.0.1:"+port+"/health"):
                    break
            except OSError:
                time.sleep(.5)
        subprocess.run(["node","tests/arclyn.mjs",port,*sys.argv[1:]],check=True)
    finally:
        for p in children:
            if p.poll() is None:
                p.terminate()
                p.wait()
