import base64
import gzip
import io
import json
import tarfile
from zipfile import ZipFile

import pytest
from fastapi import HTTPException, Response
from fastapi.testclient import TestClient

from backend.app import public, public_worker


def archive(entries):
    file = io.BytesIO()
    with tarfile.open(fileobj=file, mode="w:gz") as tar:
        for name, content in entries:
            info = tarfile.TarInfo("repo-HEAD/" + name)
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    return file.getvalue()


def test_public_routes_and_report():
    with TestClient(public.app) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert 'data-mode="public"' in home.text and '/ui/app.js' in home.text
        for name in ("app.js", "example.json", "theme.js", "assistant.css", "arclyn.css"):
            assert client.get("/ui/" + name).status_code == 200
        for path in ("/ai/runtime", "/docs", "/openapi.json", "/ui/public.js", "/ui/index.html",
                     "/ui/demo.html", "/.env", "/api/analyze/private-key"):
            assert client.get(path).status_code == 404
        for path in ("/workspace", "/analyze", "/ai/index", "/predict/defects"):
            assert client.post(path).status_code == 404
        example = client.get("/api/example")
        assert example.headers["cache-control"] == "no-store"
        assert "set-cookie" not in example.headers
        assert "frame-ancestors 'none'" in example.headers["content-security-policy"]
        body = example.json()
        assert len(body["report"]["sections"]["graph"]["nodes"]) == 37
        with ZipFile(io.BytesIO(base64.b64decode(body["exports"]["zip"]))) as z:
            assert z.testzip() is None
            assert sorted(name.split(".")[-1] for name in z.namelist()) == ["csv", "json", "md"]
            assert json.loads(z.read(next(n for n in z.namelist() if n.endswith(".json")))) == body["report"]


def test_public_only_urls():
    with TestClient(public.app) as client:
        path = "/api/analyze"
        for value in ("http://github.com/org/a", "https://github.com.invalid/org/a", "file:///tmp",
                      "https://github.com/org/..", "https://github.com/org/a?ref=dev", None):
            assert client.post(path, json={"url": value}).status_code == 422
        assert client.post(path, json={"files": []}).status_code == 422
        assert client.post(path, json={"url": "x"*513}).status_code == 413
        assert client.post(path, content="{}").status_code == 415
        assert client.post(path, json={}, headers={"sec-fetch-site":"cross-site"}).status_code == 403


def test_public_limit_and_isolation(monkeypatch):
    async def worker(url):
        return Response(url)
    monkeypatch.setattr(public, "run_worker", worker)
    with TestClient(public.app) as client:
        for i in range(4):
            url = f"https://github.com/org/repo{i}"
            res = client.post("/api/analyze", json={"url": url})
            assert res.text == url + ".git"
            assert res.headers["cache-control"] == "no-store"
        assert client.post("/api/analyze", json={"url": url}).status_code == 429
        assert client.get("/api/example").json()["report"]["repository"] == "order-service"
        assert not client.cookies
        public.app.state.recent.clear()
        public.app.state.busy = True
        assert client.post("/api/analyze", json={"url": url}).status_code == 429


@pytest.mark.parametrize("entries", [
    [("x.py", b"x"*150001)],
    [(f"{i}.py", b"pass") for i in range(101)],
    [(f"{i}.py", b"x"*140000) for i in range(6)],
])
def test_source_limits(entries):
    with pytest.raises(HTTPException) as err:
        public_worker.sources(archive(entries))
    assert err.value.status_code == 413


def test_expansion_limit(monkeypatch):
    monkeypatch.setattr(public_worker, "MAX_EXPANDED", 4096)
    with pytest.raises(HTTPException) as err:
        public_worker.sources(gzip.compress(b"x"*4097))
    assert err.value.status_code == 413


def test_worker_projects(monkeypatch):
    def fetch(url):
        return archive([("a.py", ("def " + url.split("/")[-1] + "():\n    return 1\n").encode())])
    monkeypatch.setattr(public_worker, "download", fetch)
    a, b = [public_worker.analyze("https://github.com/org/" + name) for name in ("first", "second")]
    assert a["snapshot"] != b["snapshot"]
    assert b["repository"] == "https://github.com/org/second"
    assert "a.first" not in json.dumps(b)
    assert "a.second" not in json.dumps(a)
