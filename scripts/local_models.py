"""Launch pinned llama.cpp servers only on loopback. Ctrl+C stops owned children."""
from hashlib import file_digest
from pathlib import Path
import argparse
import subprocess
import time
import os
import socket
from contextlib import ExitStack

ROOT = Path(__file__).resolve().parents[1] / "models" / "local"
HASHES = {
    "bge": "f0b2fef971e8366438bfd2d9aefea1b0115919389448806d290237f638bae999",
    "small": "1d9614638d18024d0fbb36575a15f1302a3adf044df10345688ec4f6e1c4ff32",
    "coder": "cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046",
}
PORTS = {"bge": 18081, "small": 18082, "coder": 18083}


def isolated_ports():
    """Route tests and their child processes away from any interactive servers."""
    with ExitStack() as stack:
        for name in PORTS:
            sock = stack.enter_context(socket.socket())
            sock.bind(("127.0.0.1",0))
            PORTS[name] = sock.getsockname()[1]
            key = "EMBED" if name=="bge" else name.upper()
            os.environ[f"CODEGRAPH_{key}_PORT"] = str(PORTS[name])


def verify_weights(name):
    weights = ROOT / f"{name}.gguf"
    with weights.open("rb") as f:
        if file_digest(f, "sha256").hexdigest() != HASHES[name]:
            raise ValueError("Model hash mismatch")
    return weights


def launch(name):
    weights = verify_weights(name)
    args = ["--embedding", "--pooling", "cls", "-c", "2048", "-ub", "2048"] if name == "bge" else [
        "-c", "4096", "--no-cache-prompt"]
    return subprocess.Popen([str(ROOT / "runtime" / "llama-server.exe"), "-m", str(weights),
                             "--alias", name, "--port", str(PORTS[name]), "--host", "127.0.0.1",
                             "--no-webui", "--log-disable", "-np", "1", "-t", "6", "-ngl", "0", *args],
                            cwd=ROOT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("models", nargs="+", choices=PORTS)
    children = []
    try:
        for name in parser.parse_args().models:
            children.append(launch(name))
            print(name, PORTS[name], flush=True)
        while all(p.poll() is None for p in children):
            time.sleep(1)
        raise SystemExit("Model server exited. Check available memory and ports.")
    except KeyboardInterrupt:
        pass
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
                child.wait()
