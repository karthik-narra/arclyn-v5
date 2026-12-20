"""End-to-end invariants for the release candidate, on a fresh SQLite file."""
import json
import os
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.assistant import store, insights
from backend.app.ml import registry

client = TestClient(app, base_url="http://localhost")
sample = json.loads((Path(__file__).parents[1] / "frontend/example.json").read_bytes())


@pytest.fixture(autouse=True)
def database(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DIRECTORY", tmp_path / "test storage Ω")


def save(files, **kwargs):
    body = dict(files=files, polyglot=True, **kwargs)
    response = client.post("/ai/index", json=body)
    assert response.status_code == 200, response.text
    return {"X-Index-Key": response.json()["key"]}


@pytest.mark.parametrize("experimental", [False, True])
def test_saved_preview_download_parity(experimental):
    key = save(sample["files"] + [dict(path="broken.py", source="def (")], experimental=experimental)
    snap = client.get("/ai/snapshot", headers=key).json()
    url = "/ai/reports/complete"
    with ThreadPoolExecutor(2) as workers:
        responses = list(workers.map(lambda path: client.get(path, headers=key), [url, url+"?download=true"]))
    assert all(r.is_success for r in responses)
    preview, downloaded = [r.json() for r in responses]
    for report in (preview, downloaded):
        assert report["snapshot"] == snap["repository"]["commit_sha"]
        assert report["analysis"]["created"] == snap["index"]["created"]
        assert report["analysis"]["experimental"] == experimental
        assert report["analysis"]["warnings"]
        assert "Partial coverage" in report["brief"]["summary"]
        sections = report["sections"]
        assert sections["architecture"]["metrics"] == snap["metrics"]
        assert sections["risk"]["status"] == snap["ml"]["status"]
        assert sections["quality"]["metrics"] == snap["quality"]["metrics"]
        assert sections["graph"]["edges"] == snap["edges"]
        assert "conversation" not in sections
    assert preview["sections"] == downloaded["sections"]
    assert client.get("/ai/reports/impact", headers=key).status_code == 422
    assert client.get("/ai/reports/comparison", headers=key).status_code == 422


def test_occurrences_and_unknown_coverage():
    source = "def root():\n    missing()\n    missing()\n    missing()\n"
    before = save([dict(path="a.py", source="def root(): return 1"),
                   dict(path="omitted.py", source="def omitted(): return 0")])
    after = save([dict(path="a.py", source=source)])
    a, b = [store.get(k["X-Index-Key"]) for k in (before, after)]
    b["summary"]["quality"]["skipped_files"] = [{"path": "omitted.py", "reason": "oversized"}]
    result = insights.compare(a, b)
    assert result["files"]["removed"] == []
    assert result["files"]["unknown"] == ["omitted.py"]
    assert not any(row[0] == "omitted.py" for row in result["symbols"]["removed"])
    refs = [r for r in result["unresolved"]["added"] if r["name"] == "missing"]
    assert len(refs) == 1 and refs[0]["lines"] == [2, 3, 4]
    assert not any(r[1] == "Unresolved symbol" for r in result["symbols"]["added"])
    assert not insights.compare(b, b)["unresolved"]["added"]


def test_static_semantic_match_and_span_integrity():
    key = save(sample["files"])
    q = {"question": "How is delivery cost calculated?", "routing": "deterministic"}
    results = client.post("/ai/search", headers=key, json={"question": q["question"]}).json()
    assert results["evidence"][0]["symbol"] == "shipping_fee"
    assert client.get("/ai/conversation", headers=key).json() == []
    answer = client.post("/ai/ask", headers=key, json=q).json()
    assert answer["citations"] == [1] and "fee *= 2" in answer["answer"]
    cite = answer["sources"][0]
    assert cite["path"] == "shipping.py"
    part = client.get("/ai/source/"+str(cite["id"]), headers=key).json()
    text = next(f["source"] for f in sample["files"] if f["path"] == cite["path"])
    assert part["text"] == "\n".join(text.splitlines()[cite["start"]-1:cite["end"]])
    idx = store.get(key["X-Index-Key"])
    idx["parts"][cite["id"]]["path"] = "missing.py"
    bad = {"X-Index-Key": store.save(idx)}
    assert client.get("/ai/source/"+str(cite["id"]), headers=bad).status_code == 409
    assert client.post("/ai/search", headers=bad, json={"question": q["question"]}).status_code == 409


def test_damaged_snapshot_and_missing_data():
    key = save(sample["files"])
    with store.database() as db:
        db.execute("UPDATE snapshots SET data=?", ("{",))
    assert client.get("/ai/snapshot", headers=key).status_code == 409
    assert client.get("/ai/reports/complete", headers=key).status_code == 409
    assert client.get("/ai/snapshot", headers={"X-Index-Key": "0"*64}).status_code == 404


def test_terminal_newline_module_legacy_reopen():
    key = save([dict(path="settings.py", source="enabled = True\n")])
    original = store.get(key["X-Index-Key"])
    part = original["parts"][0]
    assert part["end"] == 1 and part["text"] == "enabled = True"
    part.update(end=2, text=part["text"]+"\n")
    part["hash"] = store.digest(part["text"])
    legacy = {"X-Index-Key": store.save(original)}
    assert client.get("/ai/reports/complete", headers=legacy).is_success
    assert client.get("/ai/source/0", headers=legacy).json()["end"] == 1
    part["end"] = 3
    bad = {"X-Index-Key": store.save(original)}
    assert client.get("/ai/source/0", headers=bad).status_code == 409


def test_github_discovery_identical_for_workspace_and_saved_report(monkeypatch):
    from backend.app import workspace
    from backend.app.repository import RepositoryInfo
    original = workspace.analyze_repository

    def checkout(url, owner, name, ref, root, **kwargs):
        root.mkdir()
        (root / "README.md").write_text("# Demo")
        (root / "settings.py").write_text("enabled = True\n")
        return RepositoryInfo(owner, name, url, ref, "main", None, "a"*40)

    def analyze(*args, **kwargs):
        return original(*args, **kwargs, git_runner=checkout)

    monkeypatch.setattr(workspace, "analyze_repository", analyze)
    request = dict(repository_url="https://github.com/sample/source", polyglot=True)
    current = client.post("/workspace", json=request).json()
    key = client.post("/ai/index", json=request).json()["key"]
    saved = client.get("/ai/reports/complete", headers={"X-Index-Key": key}).json()
    assert saved["sections"]["architecture"]["metrics"] == current["metrics"]
    assert current["metrics"]["configuration_files"] == 1


def test_binary_input():
    assert client.post("/workspace", json={"files":[dict(path="binary.py", source="a\0b")]}).status_code == 422


def test_ml_dimensions_checked():
    bundle = dict(schema=registry.VERSION, features=list(registry.NAMES), family="logistic",
                  threshold=0.5, validated=True, weights=[1], bias=0)
    for field in ("mean", "median", "scale", "low", "high"):
        bundle[field] = [1] * len(registry.NAMES)
    with pytest.raises(ValueError):
        registry.validate_bundle(bundle)


def test_direction_and_quality():
    key = save([dict(path="a.py", source="from b import end as alias\ndef top(x=[]):\n    try: return alias(x)\n    except: return 0"),
                dict(path="b.py", source="def end(x): return x"),
                dict(path="other.py", source="def end(x): return 2")])
    snap = client.get("/ai/snapshot", headers=key).json()
    ids = {(n["path"], n["name"]): n["id"] for n in snap["nodes"]}
    assert len({n["id"] for n in snap["nodes"]}) == len(snap["nodes"])
    assert all({e["source"], e["target"]} <= set(ids.values()) for e in snap["edges"])
    graph = client.get("/ai/graph", params={"node": ids["b.py", "b.end"], "relationship":"CALLS"}, headers=key).json()
    assert graph["impact"] == {ids["a.py", "a.top"]: 1}
    findings = snap["quality"]["findings"]
    assert any(f["start_line"]==2 and "mutable" in f["explanation"].lower() for f in findings)
    assert any(f["start_line"]==4 and "except" in f["explanation"].lower() for f in findings)


def test_demo_has_only_public_data(tmp_path):
    from backend.app.demo import create_demo
    demo = create_demo(Path(__file__).parents[1] / "frontend")
    with TestClient(demo) as first, TestClient(demo) as second:
        assert first.get("/ready").is_success and second.get("/health").is_success
        assert first.get("/ui/report.json").content == second.get("/ui/report.json").content
        assert first.get("/ui/report.pdf").content.startswith(b"%PDF-")
        assert first.get("/ui/report.json").json()["repository"] == "order-service"
        assert not store.DIRECTORY.exists()
        for route in app.openapi()["paths"]:
            if route != "/health":
                assert first.get(route).status_code == 404
                assert second.post(route, json=sample).status_code == 404
        assert first.get("/ui/app.js").status_code == 404
        assert not store.DIRECTORY.exists()


def test_readiness_with_unavailable_storage(tmp_path, monkeypatch):
    assert client.get("/ready").json()["database"] == "available"
    blocked = tmp_path / "file"
    blocked.write_text("occupied")
    monkeypatch.setattr(store, "DIRECTORY", blocked)
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 503
    assert client.post("/ai/index", json=sample).status_code == 503


def test_saved_state_in_fresh_process():
    key = save(sample["files"])
    turn = client.post("/ai/ask", headers=key, json={
        "question": "Who calls place_order?", "routing": "deterministic"}).json()
    assert turn["citations"]
    # Use stdin to keep the ephemeral index key out of subprocess arguments.
    script = """
import json, sys
from fastapi.testclient import TestClient
from backend.app.main import app
with TestClient(app, base_url='http://localhost') as client:
    headers = json.load(sys.stdin)
    turns = client.get('/ai/conversation', headers=headers).json()
    report = client.get('/ai/reports/complete', headers=headers).json()
    assert report['snapshot'] == turns[-1]['metadata']['snapshot']
    assert len(report['sections']['graph']['nodes']) == 37
    print(json.dumps(turns[-1]['citations']))
"""
    process = subprocess.run([sys.executable, "-B", "-c", script], text=True,
                             env=dict(os.environ, CODEGRAPH_STORAGE=str(store.DIRECTORY)),
                             input=json.dumps(key), capture_output=True, timeout=30, check=True)
    assert json.loads(process.stdout) == turn["citations"]


def test_repeated_identical_and_same_line_references():
    key = save([dict(path="a.py", source="def f(): return missing() + missing()")])
    current = store.get(key["X-Index-Key"])
    refs = [e for e in current["edges"] if e["type"] == "REFERENCES"]
    assert len({e["id"] for e in refs}) == 2
    before = save([dict(path="a.py", source="def f(): return 0")])
    changes = insights.compare(store.get(before["X-Index-Key"]), current)
    assert changes["unresolved"]["added"][0]["lines"] == [1, 1]
    same = insights.compare(current, current)
    assert not any(same["files"].values())
    assert not any(same["relationships"].values())
    assert not any(same["unresolved"].values())


def test_unicode_paths_and_scoring_independence():
    files = [dict(path="café/値.py", source="def 価格(数): return 数 * 3\n")]
    result = client.post("/workspace", json=dict(files=files, include_source=True))
    assert result.status_code == 200
    assert result.json()["files"][0]["path"] == files[0]["path"]
    key = save(files)
    report = client.get("/ai/reports/complete?download=true", headers=key).json()
    assert report["sections"]["architecture"]["files"][0]["path"] == files[0]["path"]
    assert report["sections"]["risk"]["status"] == "disabled"
