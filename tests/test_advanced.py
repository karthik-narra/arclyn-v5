from scripts.benchmark import fixture, store, Concepts, retrieve, Collector, WorkspaceRequest, checked_analysis
import pytest
from fastapi import HTTPException
from backend.app.assistant.retrieval import static_answer
from backend.app.assistant.explore import paths
from backend.app.assistant import routes


def build(files):
    capture = Collector()
    report = checked_analysis(WorkspaceRequest(files=[dict(path=k, source=v) for k,v in files.items()]), capture)
    return store.build(report, capture.finish(report), Concepts())


def test_long_definition_identity():
    index = build({"big.py":"def long_task():\n" + "    x = 1\n"*70 + "    return x"})
    chunks = [p for p in index["parts"] if p["symbol"] == "long_task"]
    assert len(chunks) == 2 and chunks[0]["node"] == chunks[1]["node"]


@pytest.mark.parametrize("mode", ["keyword","semantic","hybrid"])
def test_disambiguation(mode):
    index = build({"a.py":"def lookup(): return 1", "b.py":"def lookup(): return 1"})
    assert retrieve(index,"Explain lookup",mode)["status"] == "ambiguous"
    assert retrieve(index,"Compare a.py and missing.py",mode)["status"] == "insufficient"


def test_clear_during_generation(tmp_path,monkeypatch):
    monkeypatch.setattr(store,"DIRECTORY",tmp_path)
    index = build({"a.py":"def lookup(): return 1"})
    key = store.save(index)
    epoch,_ = store.context(key)
    store.history(key,dict(status="found",sources=[index["parts"][0]]),epoch)
    body = routes.Question(question="What does it return?")
    assert "lookup" in routes.lookup(body,key,True)["query"]
    store.clear(key)
    with pytest.raises(HTTPException,match="Conversation changed"):
        store.history(key,dict(status="found"),epoch)
    assert store.history(key)==[]
    assert routes.lookup(body,key,True)["query"] == body.question


def test_explanations_and_paths():
    report,parts = fixture()
    index = store.build(report,parts,Concepts())
    for q,expected in [("Explain the architecture","Direct dependencies"),
                       ("Suggest tests for discount","amount > 5000"),
                       ("What is the impact of changing discount?","orders.place_order")]:
        answer = static_answer(index,q,retrieve(index,q))
        assert expected in answer and "[" in answer
    root = next(p["node"] for p in parts if p["symbol"]=="discount")
    assert any(len(trail)==2 for _,trail in paths(index,root,True))


def test_generated_location_checks():
    import asyncio
    from backend.app.assistant.provider import generate
    class Local:
        async def stream(self,q,result):
            yield "a.py:1-2 missing.py a.py:1 [1] [99]"
    async def answer():
        return "".join([s async for s in generate(Local(),"x",dict(status="found",
            evidence=[dict(path="a.py",start=1,end=1)]))])
    assert asyncio.run(answer())=="[unverified location] [unverified location] a.py:1 [1] [unverified]"


@pytest.mark.parametrize("suffix,source,names",[
    ("js","export const run = () => 1;",["run"]),
    ("ts","interface API {} class Repo { get(): number {return 1;} }",["API","Repo","get"]),
    ("java","class Repo { int read(){ return 1; } }",["Repo","read"]),
    ("c","int read(void) { return 1; }",["read"]),
    ("cpp","class Repo { int read() { return 1; } };",["Repo","read"]),
])
def test_syntax_adapter(suffix,source,names):
    pytest.importorskip("tree_sitter")
    from fastapi.testclient import TestClient
    from backend.app.main import app
    client = TestClient(app,base_url="http://localhost")
    def post(path,text):
        return client.post("/ai/syntax",json=dict(path=path,source=text))
    path="sample."+suffix
    response = post(path,source)
    assert response.is_success,response.text
    data = response.json()
    assert [n["name"] for n in data["nodes"][1:]]==names
    assert len(data["edges"])==len(names)
    assert post(path,"{ (").status_code==422
    assert post("../"+path,source).status_code==422
    assert post(path,"x"*24001).status_code==422


def test_memory_ingest_does_not_write_source(monkeypatch):
    from pathlib import Path
    def forbidden(*args):
        pytest.fail("Local source should stay in memory")
    monkeypatch.setattr(Path,"write_bytes",forbidden)
    index = build({"test.py":"\ufeffdef calc():\r\n    return 1\r\n"})
    assert index["parts"][0]["text"]=="def calc():\n    return 1"


def test_concurrent_search_isolation(tmp_path,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    monkeypatch.setattr(store,"DIRECTORY",tmp_path)
    keys = [store.save(build({"main.py":f"def probe(): return {value}"})) for value in (11,22)]
    with ThreadPoolExecutor(2) as pool:
        rows = list(pool.map(lambda key: routes.lookup(routes.Search(question="probe"),key),keys))
    for row,value in zip(rows,(11,22)):
        assert row["evidence"][0]["text"].endswith(str(value))


def test_saved_advanced_measurements():
    import json
    from scripts.review_advanced import review,DOCS
    assert review()==json.loads((DOCS/"advanced-review.json").read_bytes())
    for cohort in json.loads((DOCS/"advanced-ml.json").read_bytes()).values():
        assert not (set(cohort["train"]["repositories"]) & set(cohort["validation"]["repositories"]))
        for row in cohort["models"].values():
            assert sum(map(sum,row["confusion"]))==cohort["validation"]["rows"]
            assert row["specificity"]==pytest.approx(1-row["fpr"])
