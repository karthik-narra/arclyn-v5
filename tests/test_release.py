import json
import pytest
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.assistant import store

client = TestClient(app,base_url="http://localhost")
SOURCES = {
    "pkg/main.py":"def fee(value):\n    return value // 2\n",
    "frontend/math.js":"export function twice(n){ return n+n; }",
    "frontend/view.js":"import {twice} from './math.js';\nexport function draw(x){debugger;return twice(x);}",
    "types.ts":"export interface Value { n:number }\nexport class Box { read(): number {return 4;} }",
    "pkg/Child.java":"package pkg;\nclass Base {}\nclass Child extends Base { int read(){return 3;} }",
    "lib.h":"int triple(int x){return 3*x;}",
    "sample.c":'#include "lib.h"\nint calculate(){return triple(5);}',
    "demo.cpp":"namespace Demo { struct Point { int length(){return 2;} }; }",
}


@pytest.fixture(autouse=True)
def clean_db(tmp_path,monkeypatch):
    monkeypatch.setattr(store,"DIRECTORY",tmp_path/"db")


def payload(files=None,**options):
    return dict(polyglot=True,files=[dict(path=k,source=v) for k,v in (files or SOURCES).items()],**options)


def create(files=None,**options):
    res=client.post("/ai/index",json=payload(files,**options))
    assert res.status_code==200,res.text
    return {"X-Index-Key":res.json()["key"]}


@pytest.mark.parametrize("name",SOURCES)
def test_single(name):
    body=payload({name:SOURCES[name]},include_source=True,experimental=True)
    r=client.post("/workspace",json=body)
    assert r.status_code==200,r.text
    d=r.json()
    assert d["metrics"]["successful_files"]==1 and d["sources"][name]==SOURCES[name]
    if not name.endswith(".py"):
        assert d["ml"]["status"]=="disabled"
        assert "Python" in d["ml"]["reason"]


def test_mixed():
    r=client.post("/workspace",json=payload(experimental=True))
    assert r.status_code==200,r.text
    d=r.json()
    assert len(d["languages"])==6 and d["sources"]=={}
    ids={n["id"]:n for n in d["nodes"]}
    links={(ids[e["source"]]["name"],e["type"],ids[e["target"]]["name"]) for e in d["edges"]}
    assert ("draw","CALLS","twice") in links and ("calculate","CALLS","triple") in links
    assert ("Child","INHERITS","Base") in links
    assert any(f["rule_id"]=="JS01" for f in d["quality"]["findings"])
    assert d["ml"]["status"] in ("experimental","unavailable")
    assert all(row["path"].endswith(".py") for row in d["ml"].get("rows",[]))
    key=create()
    result=client.post("/ai/search",headers=key,json={"question":"twice"}).json()
    assert result["evidence"][0]["path"]=="frontend/math.js"


def test_malformed_ambiguous():
    files={"a.js":"function paint(){return 1;}","b.js":"function paint(){return 2;}",
           "use.js":"function main(){paint();}","bad.ts":"class { ("}
    d=client.post("/workspace",json=payload(files)).json()
    assert d["metrics"]["failed_files"]==1
    assert not any(e["type"]=="CALLS" for e in d["edges"])
    assert d["references"][0]["status"]=="ambiguous"
    for path in ["../x.js","file.exe","C:/bad.cpp","pkg/.git/control.c"]:
        assert client.post("/workspace",json=payload({path:"void f(){}"})).status_code==422


def test_snapshots_graph_exports():
    import io,zipfile,csv
    a=create()
    newer={**SOURCES,"frontend/math.js":"export function twice(n){ return 2*n; }",
           "calc.py":"def plus(x): return x+1"}
    del newer["demo.cpp"]
    b=create(newer)
    pair={**b,"X-Previous-Key":a["X-Index-Key"]}
    diff=client.get("/ai/compare",headers=pair).json()
    assert diff["files"]["added"]==["calc.py"] and diff["files"]["removed"]==["demo.cpp"]
    assert diff["files"]["modified"]==["frontend/math.js"]
    assert diff["risk"] is None
    assert len(client.post("/ai/history",json={"keys":list(pair.values())}).json())==2
    d=client.get("/ai/snapshot",headers=b).json()
    assert "sources" not in d
    ids={n["name"]:n["id"] for n in d["nodes"]}
    g=client.get("/ai/graph",params={"node":ids["draw"],"target":ids["twice"]},headers=b).json()
    assert g["path"]==[ids["draw"],ids["twice"]]
    assert g["outgoing"][0]["confidence"]=="inferred"
    assert client.get("/ai/graph",params={"node":ids["twice"]},headers=b).json()["blast_radius"]>=1
    assert client.get("/ai/symbols?language=javascript&q=twice",headers=b).json()["results"]
    for section in ("architecture","graph","dependencies","quality","risk","impact","tests","comparison",
                    "languages","performance","security","intelligence","conversation","evaluation","complete"):
        r=client.get("/ai/reports/"+section,headers=pair,params={"node":ids["twice"]})
        assert r.is_success
        if section=="complete":
            assert {"architecture","impact","comparison","evaluation"} <= r.json()["sections"].keys()
            assert "conversation" not in r.json()["sections"]
        else:
            assert section in r.json()["sections"]
        assert r.json()["brief"]["repository"]=="Local project"
        pdf=client.get("/ai/reports/"+section,headers=pair,params={"node":ids["twice"],"format":"pdf"})
        assert pdf.headers["content-type"]=="application/pdf" and pdf.headers["cache-control"]=="no-store"
        assert pdf.content.startswith(b"%PDF-") and pdf.content.rstrip().endswith(b"%%EOF")
        assert b"Executive summary" in pdf.content and r.json()["snapshot"].encode() in pdf.content
        assert all(key.encode() not in pdf.content for key in pair.values())
    r=client.get("/ai/reports/complete?format=zip",headers=pair)
    assert r.headers["content-type"]=="application/zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert z.testzip() is None and len(z.namelist())==3
        for name in z.namelist():
            content=z.read(name).decode("utf-8-sig")
            assert a["X-Index-Key"] not in content and b["X-Index-Key"] not in content
            if name.endswith(".json"):
                assert json.loads(content)["snapshot"]==diff["snapshot"]
            elif name.endswith(".csv"):
                assert next(csv.reader(io.StringIO(content)))==["field","value"]
            else:
                assert content.startswith("# codegraph")


def test_conversation_configuration():
    a,b=create(),create()
    chat=client.post("/ai/conversation",headers=a).json()["conversation"]
    h={**a,"X-Conversation-Key":chat}
    q=dict(question="What does twice return?",conversation=chat,routing="deterministic",
           embedding="concepts",path="frontend/math.js",symbol="twice")
    turn=client.post("/ai/ask",headers=a,json=q).json()
    assert turn["metadata"]["method"]=="static" and "n+n" in turn["answer"]
    assert turn["sources"][0]["path"]==q["path"]
    assert client.post("/ai/regenerate",headers=h).json()["answer"]==turn["answer"]
    assert client.get("/ai/conversation",headers=a).json()==[]
    assert len(client.get("/ai/conversation",headers=h).json())==2
    assert client.post("/ai/ask",headers=b,json=q).status_code==404
    assert client.post("/ai/ask",headers=a,json={**q,"embedding":"bge"}).status_code==409
    assert client.delete("/ai/conversation",headers=h).is_success
    assert client.get("/ai/conversation",headers=h).status_code==404
    assert client.get("/ai/capabilities",headers=a).json()["index"]["ready"]


def test_export_safety():
    import csv,io
    from backend.app.assistant.services import render
    values=["=1+1","  @bad","\tbad","-5","+2","\rformula"]
    rows=list(csv.reader(io.StringIO(render("ok",values,"csv").decode("utf-8-sig"))))
    assert all(r[1].startswith("'") for r in rows[1:])
    h=create({"file.js":"const password = 'not-a-public-value';\nfunction greet(){}"})
    assert "not-a-public-value" not in client.get("/ai/reports/complete",headers=h).text
    assert "not-a-public-value" not in client.get("/ai/source/0",headers=h).text


def test_short_names_and_finding_context():
    key=create({"a.c":"int count(){return 1;}", "demo.js":"function inspect(){debugger;debugger;}"})
    report=client.get("/ai/snapshot",headers=key).json()
    items=[f for f in report["quality"]["findings"] if f["rule_id"]=="JS01"]
    assert len({f["issue_id"] for f in items})==2
    assert {f["related_symbol"] for f in items}=={"inspect"}
    assert client.post("/workspace",json=payload({".GIT/file.c":"void f(){}"})).status_code==422


def test_snapshot_cycles_and_stability():
    files={"a.js":"import {b} from './b.js';\nexport function a(){return b();}",
           "b.js":"import {a} from './a.js';\nexport function b(){return a();}"}
    pair=create(files)
    one=client.get("/ai/snapshot",headers=pair).json()
    two=client.get("/ai/snapshot",headers=create(files)).json()
    assert one["nodes"]==two["nodes"] and one["edges"]==two["edges"]
    cycles=client.get("/ai/graph?relationship=CALLS",headers=pair).json()["cycles"]
    assert len(cycles)==1 and len(cycles[0])==2
    assert client.get("/ai/graph?node=missing",headers=pair).status_code==404


def test_selected_duplicate():
    key=create({"dir/a.js":"function calculate(){return 11;}","other/a.js":"function calculate(){return 22;}"})
    query={"question":"What does calculate return?","routing":"deterministic"}
    assert client.post("/ai/ask",headers=key,json=query).json()["status"]=="ambiguous"
    turn=client.post("/ai/ask",headers=key,json=dict(query,path="other/a.js",symbol="calculate")).json()
    assert "22" in turn["answer"] and "11" not in turn["answer"]
    assert all(p["path"]=="other/a.js" for p in turn["sources"] if p["symbol"]=="calculate")


def test_cross_chat_deletion_and_stale_writes():
    from fastapi import HTTPException
    key=create()
    token=key["X-Index-Key"]
    chat=store.new_chat(token)
    epoch,_=store.context(token,chat)
    store.clear(token,chat=chat)
    with pytest.raises(HTTPException):
        store.history(token,{"answer":"late"},epoch,chat)
    assert store.history(token)==[]
    assert client.get("/ai/reports/conversation",headers={**key,"X-Conversation-Key":chat}).status_code==404
    assert client.post("/analyze",content=b" " * 12000001).status_code==413


def test_real_health_contract(monkeypatch):
    for prefix in ("SMALL","CODER","OLLAMA","EMBED"):
        monkeypatch.setenv("CODEGRAPH_"+prefix+"_PORT","invalid")
    data=client.get("/ai/capabilities?probe=true").json()
    assert data["bge"]=="not configured" and data["models"]["coder"]["state"]=="not configured"
    assert all(data[k]=="available" for k in ("analysis","graph","reports","rag"))
    assert data["elapsed_ms"]>0


def test_final_records_and_contract():
    from pathlib import Path
    root=Path(__file__).parents[1]
    def read(name):
        return json.loads((root/"artifacts/evaluations"/(name+".json")).read_bytes())
    contract=read("backend-openapi")
    assert set(contract["paths"])==set(app.openapi()["paths"])
    results=read("final-intelligence")
    fixture=json.loads((root/"tests/final_cases.json").read_bytes())
    assert fixture["cases"]==results["cases"]
    for name,stats in read("final-review")["models"].items():
        rows=stats["cases"]
        assert len(rows)==len(fixture["cases"])==len(results["answers"][name])
        for field in ("complete","grounded","strict","unsupported","fullySupported"):
            assert sum(r.get(field,False) for r in rows)==stats[field]
        for case,row,turn in zip(fixture["cases"],rows,results["answers"][name],strict=True):
            assert row["q"]==case[1]==turn["question"]
            refs=[turn["sources"][i-1] for i in turn["citations"]]
            assert {f"{s['path']}:{s['start']}" for s in refs}==set(row.get("cited",[]))
            for source in refs:
                assert 1<=source["start"]<=source["end"]<=len(fixture["sources"][source["path"]].splitlines())
    data=read("final-ml")["snapshot"]
    assert sum(data["splits"]["fresh"]["repositories"].values())==639
    assert len(data["splits"]["fresh"]["repositories"])==4
    for model in data["models"].values():
        (tn,fp),(fn,tp)=model["fresh"]["confusion"]
        assert tn+fp+fn+tp==639 and fn+tp==48
