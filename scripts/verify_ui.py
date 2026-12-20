"""Opt-in end-to-end verification with real local inference and public GitHub."""
from pathlib import Path
import subprocess
import sys
import time

from local_models import launch, isolated_ports

if __name__ == "__main__":
    isolated_ports()
    children = []
    try:
        for model in ("bge", "coder", "small"):
            children.append(launch(model))
        time.sleep(4)
        if any(p.poll() is not None for p in children):
            raise SystemExit("Local model startup failed. Check ports.")
        subprocess.run(["node", "tests/browser.mjs", "--models", "--github"],
                       cwd=Path(__file__).resolve().parents[1], check=True)
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
                child.wait()
