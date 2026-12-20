"""Opt-in network check. Run via python tests/live_check.py from the repo root."""
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.main import app


def run():
    with TestClient(app) as client:
        def call(path, body=None):
            response = client.get(path) if body is None else client.post(path, json=body)
            print(path, response.status_code, len(response.content), "bytes")
            response.raise_for_status()
            return response.json()

        assert call("/health")["status"] == "ok"
        source = {"source_code": "def answer(): return 42"}
        call("/analyze", source)
        call("/analyze/quality/source", source)
        model = call("/ml/model/info")
        assert call("/ml/model/metrics")["model_version"] == model["model_version"]
        repo = {"repository_url": "https://github.com/pallets/markupsafe"}
        work = call("/workspace", {**repo, "experimental": True})
        repo["commit"] = work["repository"]["commit_sha"]
        print(repo["commit"], work["duration_ms"], "ms")
        assert call("/analyze/repository", repo)["metrics"] == work["metrics"]
        graph = call("/analyze/graph", repo)["graph"]
        assert {n["id"] for n in graph["nodes"]} == {n["id"] for n in work["nodes"]}
        assert len(graph["edges"]) == len(work["edges"])
        quality = call("/analyze/quality", repo)
        assert quality["findings"] == work["quality"]["findings"]
        predictions = call("/predict/defects", repo)
        assert predictions["commit_sha"] == repo["commit"]
        assert predictions["scored_files"] == work["ml"]["scored"]
        assert [(p["file_path"], p["score"]) for p in predictions["predictions"][:50]] == [
            (r["path"], r["score"]) for r in work["ml"]["rows"]
        ]
        print("Parity passed", len(graph["nodes"]), len(graph["edges"]),
              len(quality["findings"]), predictions["scored_files"])


if __name__ == "__main__":
    run()
