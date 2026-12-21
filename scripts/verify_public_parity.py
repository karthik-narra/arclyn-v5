"""Local only. Run with .venv Python, installed Node, Playwright and Chrome."""
from contextlib import ExitStack
import os
import secrets
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
BEFORE = ROOT / "artifacts/runs/cloud-7479e12d"


def stop(child):
    if child.poll() is None:
        child.terminate()
        child.wait(timeout=10)


def serve(stack, cwd, storage, mode, built=False, fixture=False, browser_ai=False):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "TEMP", "TMP", "USERPROFILE") if k in os.environ}
    env.update(ARCLYN_MODE=mode, ARCLYN_ASSETS="built" if built else "source", PYTHONUTF8="1",
               CODEGRAPH_STORAGE=str(storage / port), CODEGRAPH_OLLAMA_PORT="17998")
    if mode == "public":
        env["RENDER"] = "true"
        if browser_ai:
            env["ARCLYN_BROWSER_AI"] = "distilbert"
    args = [sys.executable, "-B"]
    if fixture:
        args.extend([str(ROOT / "tests/public_fixture.py"), port])
    else:
        args.extend(["-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1",
                     "--port", port, "--no-access-log", "--no-proxy-headers", "--log-level", "warning",
                     "--limit-concurrency", "48", "--timeout-keep-alive", "5"])
    child = subprocess.Popen(args, cwd=cwd, env=env)
    stack.callback(stop, child)
    url = "http://127.0.0.1:" + port
    for _ in range(100):
        if child.poll() is not None:
            raise RuntimeError("Server failed to start")
        try:
            with urllib.request.urlopen(url + "/ready", timeout=2):
                return url
        except OSError:
            time.sleep(.2)
    raise RuntimeError("Server readiness timeout")


if __name__ == "__main__":
    os.chdir(ROOT)
    suite = sys.argv[1] if len(sys.argv) > 1 else "compare"
    if suite not in {"compare", "smoke", "motion", "responsive", "github", "fixture", "revisions", "browser", "qwen"}:
        sys.exit("Unknown parity suite")
    output = ROOT / "artifacts/runs" / ("parity-" + secrets.token_hex(5))
    output.mkdir(parents=True)
    print("Local evidence", output, flush=True)
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        work = Path(tmp)
        if suite in {"browser", "qwen"}:
            url = serve(stack, ROOT, work, "public", browser_ai=True)
            check = "tests/public-qwen.mjs" if suite == "qwen" else "tests/browser-qa.mjs"
            subprocess.run(["node", check, url], check=True,
                           env={**os.environ, "ARCLYN_VERIFY_DIR": str(output) + os.sep})
            sys.exit(0)
        if suite == "fixture":
            urls = [serve(stack, ROOT, work, "public", fixture=True)]
        else:
            # A clean build avoids replacing a user's pre-existing dist or touching SQLite.
            shutil.copytree(ROOT / "frontend", work / "frontend")
            shutil.copytree(ROOT / "backend", work / "backend", ignore=shutil.ignore_patterns("__pycache__"))
            subprocess.run(["node", str(ROOT / "scripts/evidence-build.mjs"), "--check"], check=True, cwd=work)
            subprocess.run(["node", str(ROOT / "scripts/build.mjs")], check=True, cwd=work)
            reference = BEFORE if BEFORE.is_dir() else ROOT
            urls = [serve(stack, reference, work, "local"), serve(stack, work, work, "public", True),
                    serve(stack, ROOT, work, "public")]
            if BEFORE.is_dir():
                urls.append(serve(stack, BEFORE, work, "public"))
        if suite == "github":
            subprocess.run(["node", "tests/public.mjs", urls[1]], check=True)
        else:
            subprocess.run(["node", "tests/public-parity.mjs", suite, str(output), *urls], check=True)
