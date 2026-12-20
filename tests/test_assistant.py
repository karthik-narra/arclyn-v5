import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from backend.app.assistant import store
from backend.app.assistant.chunks import Collector
from backend.app.assistant.vectors import Concepts, cosine
from backend.app.workspace import WorkspaceRequest, checked_analysis


@pytest.fixture(autouse=True)
def scratch(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DIRECTORY", tmp_path / "indexes")


def example():
    return json.loads((Path(__file__).parents[1] / "frontend/example.json").read_bytes())


def make(data, previous=None):
    capture = Collector()
    report = checked_analysis(WorkspaceRequest(**data), capture)
    return store.build(report, capture.finish(report), Concepts(), previous)


def test_spans_and_metadata():
    data = example()
    index = make(data)
    files = {f["path"]: f["source"].split("\n") for f in data["files"]}
    for p in index["parts"]:
        assert p["text"] == "\n".join(files[p["path"]][p["start"]-1:p["end"]])
        assert p["node"] and p["snapshot"] == index["snapshot"]
    p = next(p for p in index["parts"] if p["symbol"] == "place_order")
    assert (p["start"], p["end"]) == (7, 14)


def test_reuse_and_isolation():
    data = example()
    original = make(data)
    key = store.save(original)
    data["files"][0]["source"] += "\ndef extra(): return 1"
    updated = make(data, store.get(key))
    assert 0 < updated["reused"] < len(updated["vectors"])
    newer = store.save(updated)
    assert store.stale(original, updated["snapshot"])
    store.history(key, {"answer": "private"})
    assert not store.history(newer)
    store.clear(key, True)
    with pytest.raises(HTTPException):
        store.get(key)
    assert store.get(newer) == updated


def test_redaction_and_concepts():
    source = "class Book:\n    def save(self):\n        password = 'never-reveal'\n"
    obj = make({"files": [{"path": "app.py", "source": source}]})
    assert "never-reveal" not in json.dumps(obj)
    assert any(p["kind"] == "Method" for p in obj["parts"])
    x, y = Concepts().encode(["ship", "delivery"])
    assert cosine(x, y) == 1

from backend.app.assistant.retrieval import retrieve


def test_direction_and_unique_citations():
    index = make(example())
    result = retrieve(index, "What changes if I change place_order?")
    assert {p["symbol"] for p in result["evidence"][:3]} == {"place_order","submit","test_checkout"}
    assert any("CALLS" in s for s in result["links"])
    for mode in ("semantic", "keyword", "hybrid"):
        parts = retrieve(index, "Where is shipping_fee defined?", mode, 10)["evidence"]
        assert len({(p["path"], p["start"]) for p in parts}) == len(parts)
    assert retrieve(index, "Where is OAuth authentication implemented?")["status"] == "insufficient"


def test_ambiguous_symbol():
    data = {"files": [{"path": p, "source": "def compute(): return 0"} for p in ("one.py", "two.py")]}
    index = make(data)
    assert retrieve(index, "Explain compute")["status"] == "ambiguous"
    assert retrieve(index, "Explain compute in two.py")["evidence"][0]["path"] == "two.py"

from fastapi.testclient import TestClient
from backend.app.assistant import routes
from backend.app.assistant.vectors import Offline
from backend.app.main import app

client = TestClient(app, base_url="http://127.0.0.1")


def create():
    res = client.post("/ai/index", json=example())
    assert res.status_code == 200, res.text
    return {"X-Index-Key": res.json()["key"]}


def test_api_lifecycle():
    headers = create()
    status = client.get("/ai/index", headers=headers).json()
    assert status["chunks"] >= 8 and not status["stale"]
    assert client.get("/ai/index?snapshot=other", headers=headers).json()["stale"]
    assert client.get("/ai/index").status_code == 422
    assert client.get("/ai/source/-1", headers=headers).status_code == 404
    assert client.get("/ai/source/0", headers={"X-Index-Key": "0"*64}).status_code == 404
    assert client.post("/ai/search", json={"question":"shipping", "snapshot":"0"*40},
                       headers=headers).status_code == 409
    updated = client.post("/ai/index", json=example(), headers={"X-Previous-Key": headers["X-Index-Key"]})
    assert updated.json()["reused"] > 0
    assert client.delete("/ai/index", headers=headers).is_success
    assert client.get("/ai/index", headers=headers).status_code == 404


def test_docs_and_boundaries():
    data = example()
    data["files"].append({"path": "README.md", "source": "# Moonbase configuration"})
    response = client.post("/ai/index", json=data)
    assert response.is_success
    headers = {"X-Index-Key": response.json()["key"]}
    assert client.post("/ai/search", json={"question":"Moonbase"}, headers=headers).json()["evidence"][0]["path"] == "README.md"
    for path in ("../README.md", "C:/x.py", ".env", ".model-key", "//host/a.py"):
        data["files"][-1]["path"] = path
        assert client.post("/ai/index", json=data).status_code == 422
    assert client.post("/ai/index", json=example(), headers={"Origin":"https://outside.example"}).status_code == 403
    assert client.post("/ai/search", content=b"x"*32001, headers=headers).status_code == 413
    assert client.post("/ai/ask", json={"question":"shipping","model":"http://localhost"},headers=headers).status_code == 422


def test_stream_and_abstain(monkeypatch):
    class Fake:
        async def stream(self, question, result):
            assert result["evidence"][0]["symbol"] == "shipping_fee"
            yield "Shipping fee [1]. "
            yield "Unknown [99]."
    monkeypatch.setattr(routes, "providers", lambda: {"coder": Fake()})
    headers = create()
    def ask(question):
        return client.post("/ai/stream", json={"question": question}, headers=headers)
    lines = [json.loads(s) for s in ask("Explain shipping_fee").text.splitlines()]
    assert [s["event"] for s in lines] == ["evidence","text","text","text","text","done"]
    assert "Unverified interpretation" in lines[-1]["answer"]
    assert "Static function" in lines[-1]["answer"]
    assert "[unverified]" in lines[-1]["answer"]
    assert client.get("/ai/source/"+str(lines[-1]["sources"][0]["id"]), headers=headers).json()["start"] == 1
    assert json.loads(ask("Where is OAuth authentication?").text.splitlines()[-1])["status"] == "insufficient"
    assert len(client.get("/ai/conversation", headers=headers).json()) == 2
    client.delete("/ai/conversation", headers=headers)
    assert not client.get("/ai/conversation", headers=headers).json()


def test_offline(monkeypatch):
    class Missing:
        async def stream(self, question, result):
            raise Offline
            yield
    monkeypatch.setattr(routes, "providers", lambda: {"coder": Missing()})
    headers = create()
    q = {"question":"Explain shipping_fee"}
    assert client.post("/ai/ask", json=q,headers=headers).status_code == 503
    response = client.post("/ai/stream", json=q,headers=headers)
    assert json.loads(response.text.splitlines()[-1])["event"] == "error"
    assert not client.get("/ai/conversation",headers=headers).json()
