import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.main import app
from backend.app.ml import registry
from backend.app.workspace import WorkspaceRequest, ingest

client = TestClient(app)

def snapshot(path="pkg/core.py", source="raise RuntimeError('never run')"):
    return {"files": [{"path": path, "source": source}]}


@pytest.mark.parametrize("payload", [
    {}, {"files": []}, snapshot("../file.py"), snapshot("C:/file.py"),
    snapshot("a\\b.py"), snapshot("/file.py"), snapshot("file.js"),
    {"files": snapshot()["files"] * 2}, {"repository_url": "http://localhost/a/b"},
    {"repository_url": "https://github.com/a/b", "ref": "--upload-pack"},
    {"repository_url": "https://github.com/a/b", **snapshot()},
])
def test_reject_input(payload):
    with pytest.raises(ValidationError):
        WorkspaceRequest(**payload)


def test_static_snapshot():
    result = ingest(WorkspaceRequest(**snapshot()), None)
    assert result["metrics"]["successful_files"] == 1
    assert result["files"][0]["path"] == "pkg/core.py"



def test_workspace(monkeypatch):
    def missing():
        raise registry.Unavailable
    monkeypatch.setattr(registry, "load", missing)
    data = snapshot("lib.py", "def run(x): return x")
    data["files"].append({"path": "app.py", "source": "from lib import run\nrun(1)"})
    data["files"].append({"path": "bad.py", "source": "def ("})
    res = client.post("/workspace", json={**data, "experimental": True})
    assert res.status_code == 200
    body = res.json()
    assert body["ml"]["status"] == "unavailable"
    assert body["metrics"]["failed_files"] == 1
    assert body["quality"]["analysis_coverage"]["successfully_parsed_files"] == 2
    assert any(e["type"] == "CALLS" for e in body["edges"])
    assert "return x" not in res.text


def test_reject_bad_sources():
    for data in (snapshot(source="def ("), snapshot("../escape.py"), {}):
        assert client.post("/workspace", json=data).status_code == 422
    assert client.post("/workspace", content=b"x"*12_000_001).status_code == 413
    assert client.post("/workspace", json=snapshot(source="界"*200_000)).status_code == 413


def test_static_ui_and_example():
    response = client.get("/")
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert client.get("/ui/.model-key").status_code == 404
    example = client.get("/ui/example.json").json()
    result = client.post("/workspace", json=example).json()
    assert result["metrics"]["successful_files"] == len(example["files"])
    assert result["ml"]["status"] == "disabled"
    assert result["quality"]["metrics"]["total_findings"] > 0
    ids = {n["id"] for n in result["nodes"]}
    assert all({e["source"], e["target"]} <= ids for e in result["edges"])


def test_upload_identity():
    entries = snapshot("a.py")["files"] + snapshot("b.py")["files"]
    def identity(files):
        return client.post("/workspace", json={"files": files}).json()["repository"]["commit_sha"]
    assert identity(entries) == identity(entries[::-1])
    assert identity(entries) != identity(entries[:1])


@pytest.mark.parametrize("exception,status", [
    ("RepositoryTimeoutError", 504), ("RepositoryError", 502),
    ("RepositoryResourceError", 413), ("GraphAnalysisTimeoutError", 504),
])
def test_sanitized_failure(monkeypatch, exception, status):
    from backend.app import workspace

    def fail(*args):
        raise getattr(workspace, exception)("private error")

    monkeypatch.setattr(workspace, "ingest", fail)
    response = client.post("/workspace", json={"repository_url": "https://github.com/a/b"})
    assert response.status_code == status
    assert "private error" not in response.text


def test_empty_repository(monkeypatch):
    from backend.app import workspace
    monkeypatch.setattr(workspace, "ingest", lambda *_: {"files": [], "metrics": {"successful_files": 0}})
    assert client.post("/workspace", json={"repository_url": "https://github.com/a/b"}).status_code == 422
