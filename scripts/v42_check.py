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
        if sys.argv[1] == "demo":
            os.environ["ARCLYN_MODE"] = "demo"
        output = Path(os.environ.get("ARCLYN_VERIFY_DIR", "artifacts/runs/" + sys.argv[1]))
        output.mkdir(exist_ok=True, parents=True)
        os.environ["ARCLYN_VERIFY_DIR"] = output.as_posix() + "/"
        for name in sys.argv[2:]:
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
                if children[-1].poll() is not None:
                    raise RuntimeError("Test server failed to start")
                time.sleep(.5)
        else:
            raise RuntimeError("Test server readiness timed out")
        cases = {"rc":"release", "demo":"demo", "perf":"v5-perf", "accept":"v5-accept",
                 "recovery":"v42-recovery", "cost":"v42-cost", "firefox":"v42-firefox",
                 "baseline":"v42-repro", "suite":"v42", "integration":"v42-integration"}
        if sys.argv[1] == "retrieval":
            import json
            from benchmark import run
            results = run()
            for name, row in results.items():
                print(name, row["chunks"], row["build_ms"], {k: row[k]["mean"]["recall5"] for k in ("hybrid","keyword","semantic")})
            (output/"retrieval.json").write_text(json.dumps(results, indent=2))
        else:
            subprocess.run(["node",f"tests/{cases[sys.argv[1]]}.mjs",port,*sys.argv[2:]],check=True)
    finally:
        for p in children:
            if p.poll() is None:
                p.terminate()
                p.wait()
