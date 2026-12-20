"""Run the Windows batch launcher twice in a disposable session without opening GUI tabs."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.request import ProxyHandler, build_opener


def main():
    project = Path(__file__).resolve().parents[1]
    command = ["cmd.exe", "/d", "/c", "Start-Arclyn.bat", "--no-browser"]
    http = build_opener(ProxyHandler({}))
    with tempfile.TemporaryDirectory() as temp:
        env = dict(os.environ, CODEGRAPH_STORAGE=temp)
        env.setdefault("ARCLYN_VERIFY_DIR", "artifacts/runs/managed/")
        start = time.monotonic()
        with subprocess.Popen(command, cwd=project, env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as owner:
            try:
                for line in owner.stdout:
                    print(line.rstrip(), flush=True)
                    if "Startup incomplete" in line or "could not start" in line:
                        raise RuntimeError(line)
                    if line.startswith("Arclyn ready "):
                        url = line.split()[-1]
                        break
                else:
                    raise RuntimeError("No browser handoff")
                first = round((time.monotonic() - start) * 1000)
                with http.open(url + "ai/runtime", timeout=8) as response:
                    state = json.load(response)
                    assert state["managed"] and state["ready"]
                start = time.monotonic()
                repeat = subprocess.run(command, cwd=project, env=env, input="", text=True,
                                        capture_output=True, timeout=120, check=True)
                assert "Arclyn ready " + url in repeat.stdout
                second = round((time.monotonic() - start) * 1000)
                if "--v5" in sys.argv:
                    subprocess.run(["node", "tests/v5-live.mjs", url], cwd=project, env=env,
                                   check=True, timeout=480)
            finally:
                if owner.poll() is None:
                    owner.communicate(input="\n", timeout=55)
        assert owner.returncode == 0
        try:
            http.open(url + "ai/runtime", timeout=5).close()
        except OSError:
            pass
        else:
            raise RuntimeError("Session listener remained open")
        result = dict(startupMs=first, duplicateMs=second, ready=True, enterShutdown=True)
        print(result)
        output = project / os.getenv("ARCLYN_BATCH_RESULT", "artifacts/runs/managed/batch.json")
        output.parent.mkdir(exist_ok=True, parents=True)
        output.write_text(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
