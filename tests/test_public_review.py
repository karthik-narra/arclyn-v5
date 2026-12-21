import io
import json
import secrets
from zipfile import ZipFile

from fastapi import Response
from fastapi.testclient import TestClient
import pytest

from backend.app import public, public_worker
from test_public import archive


def tab():
    return {"X-Arclyn-Tab": secrets.token_hex(32), "sec-fetch-site": "same-origin"}


def test_browser_ai_isolates_worker_and_disables_cloud(monkeypatch, tmp_path):
    monkeypatch.setenv("ARCLYN_PUBLIC_AI", "cloudflare-free")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", secrets.token_hex(16))
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", secrets.token_urlsafe(32))
    monkeypatch.setenv("ARCLYN_BROWSER_AI", "distilbert")
    monkeypatch.setattr(public, "RUNTIME", tmp_path)
    for name in public.RUNTIME_FILES | public.GGUF_FILES:
        (tmp_path / name).write_bytes(b"test")
    (tmp_path / "private.txt").write_text("private")
    with TestClient(public.app) as client:
        home = client.get("/")
        assert 'data-ai="browser"' in home.text
        assert "wasm-unsafe-eval" not in home.headers["content-security-policy"]
        assert "worker-src blob:" not in home.headers["content-security-policy"]
        assert "worker-src blob:" in client.get("/ui/qwen-worker.js").headers["content-security-policy"]
        assert client.get("/runtime/wllama-4.1.0/private.txt").status_code == 404
        assert client.get("/runtime/wllama-4.1.0/wllama.wasm").headers["content-type"] == "application/wasm"
        assert "wasm-unsafe-eval" in client.get("/ui/browser-worker.js").headers["content-security-policy"]
        assert client.get("/runtime/3.8.1/private.txt").status_code == 404
        assert client.get("/runtime/3.8.1/transformers.min.js").status_code == 200
        assert not client.get("/ready").json()["cloud_configured"]
        assert "x-arclyn-context" not in client.get("/api/example", headers=tab()).headers
        assert client.post("/api/assist", json={}).status_code == 404


@pytest.fixture
def browser(monkeypatch):
    monkeypatch.delenv("ARCLYN_PUBLIC_AI", raising=False)
    with TestClient(public.app) as client:
        yield client


def test_workspace_and_isolation(browser):
    owner = tab()
    r = browser.get("/api/example", headers=owner)
    w = r.json()
    assert "place_order" in w["sources"]["orders.py"]
    assert "set-cookie" not in r.headers
    key = r.headers["X-Arclyn-Review"]
    headers = {**owner, "X-Arclyn-Review": key}
    graph = "/api/review/graph"
    assert browser.get(graph, headers=owner).status_code == 410
    assert browser.get(graph, headers={**headers, **tab()}).status_code == 410
    assert browser.get(graph, headers={**headers, "sec-fetch-site": "cross-site"}).status_code == 403
    assert browser.get(graph, headers=headers, params={"depth": 13}).status_code == 422
    node = next(n["id"] for n in w["nodes"] if n["name"] == "orders.place_order")
    trace = browser.get(graph, headers=headers, params={"node": node}).json()
    assert "api.py" in trace["affected_files"]
    assert "tests/test_orders.py" in trace["related_tests"]
    assert "sources" not in json.loads(public.app.state.reviews.entries[key][1])
    assert browser.get("/api/review/reports/conversation", headers=headers).status_code == 404
    assert browser.get("/api/review/reports/comparison", headers=headers).status_code == 422
    for section in ("complete", "architecture", "graph", "dependencies", "quality", "risk", "impact",
                    "tests", "intelligence", "languages", "performance", "security", "evaluation"):
        result = browser.get("/api/review/reports/" + section, headers=headers, params={"node": node})
        assert result.headers["cache-control"] == "no-store"
        report = result.json()
        assert report["snapshot"] == w["repository"]["commit_sha"]
        assert report["section"] == section
        assert report["brief"]["metrics"]
        if section != "complete":
            assert list(report["sections"]) == [section]
    for fmt in ("json", "pdf", "zip", "md", "csv"):
        file = browser.get("/api/review/reports/complete", headers=headers,
                           params={"format": fmt, "download": True})
        assert file.status_code == 200 and "attachment" in file.headers["content-disposition"]
        assert key.encode() not in file.content and owner["X-Arclyn-Tab"].encode() not in file.content
        if fmt == "zip":
            with ZipFile(io.BytesIO(file.content)) as z:
                assert z.testzip() is None
        if fmt == "pdf":
            assert file.content.startswith(b"%PDF")
    for _ in range(16):
        browser.get("/api/example", headers=owner)
    assert len(public.app.state.reviews.entries) == 16
    assert browser.get(graph, headers=headers).status_code == 410


def test_compare_public_revisions(browser, monkeypatch):
    def download(url, revision):
        return archive([("main.py", f"def total(): return {revision[-1]}".encode())])

    async def worker(url, *, revision, workspace):
        assert workspace
        data = {}
        report = public_worker.analyze(url, revision=revision, workspace=data)
        return Response(public_worker.package(report, data), media_type="application/json")

    monkeypatch.setattr(public_worker, "download", download)
    monkeypatch.setattr(public, "run_worker", worker)
    owner = tab()

    def analyze(ref, name="shop"):
        return browser.post("/api/analyze", headers=owner,
                            json={"url": "https://github.com/org/" + name, "ref": ref})

    for ref in ("../a", "a?url=x", "/main", "x#tag", "a%20", "a//b", 42):
        assert analyze(ref).status_code == 422
    before, after = analyze("feature/v1"), analyze("v2")
    assert "return 2" in after.json()["sources"]["main.py"]
    headers = {**owner, "X-Arclyn-Review": after.headers["X-Arclyn-Review"],
               "X-Arclyn-Baseline": before.headers["X-Arclyn-Review"]}
    diff = browser.get("/api/review/compare", headers=headers).json()
    assert diff["files"]["modified"] == ["main.py"]
    preview = browser.get("/api/review/reports/comparison", headers=headers).json()
    assert preview["sections"]["comparison"] == diff
    headers["X-Arclyn-Baseline"] = analyze("v3", "other").headers["X-Arclyn-Review"]
    assert browser.get("/api/review/compare", headers=headers).status_code == 409


def test_review_expiry_and_private_boundary(browser, monkeypatch):
    from backend.app import public_review
    from backend.app.assistant import store

    def forbidden(*args, **kwargs):
        pytest.fail("Public access must not use a local snapshot or conversation.")

    for name in ("get", "save", "history", "database"):
        monkeypatch.setattr(store, name, forbidden)
    monkeypatch.setattr(public_review, "TTL", 0)
    headers = tab()
    res = browser.get("/api/example", headers=headers)
    headers["X-Arclyn-Review"] = res.headers["X-Arclyn-Review"]
    assert browser.get("/api/review/reports/complete", headers=headers).status_code == 410
    for route in ("index", "runtime", "runtime/coder", "models", "conversation", "source/0",
                  "snapshot", "stream", "general", "history", "capabilities"):
        assert browser.get("/api/review/" + route, headers=headers).status_code == 404
        assert browser.get("/ai/" + route, headers=headers).status_code == 404
        assert browser.post("/ai/" + route, headers=headers).status_code == 404


def test_workspace_redacts_source_and_omits_it_from_report(browser, monkeypatch):
    marker = secrets.token_hex(24)
    source = ('def main():\n    password = "' + marker + '"\n    return 1\n').encode()
    monkeypatch.setattr(public_worker, "download", lambda url: archive([("main.py", source)]))
    data = {}
    report = public_worker.analyze("https://github.com/org/shop", workspace=data)
    assert "def main" in data["sources"]["main.py"]
    assert marker not in json.dumps(data)
    assert "def main" not in json.dumps(report)
    assert marker not in json.dumps(report)
