"""V4.2 deterministic properties and isolated local contract checks."""
import json
import os
from pathlib import Path
import re
import pytest
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.assistant import store, routes
from backend.app.assistant.vectors import Concepts
from backend.app.assistant.provider import messages

client=TestClient(app,base_url="http://localhost")
ROOT=Path(__file__).resolve().parents[1]
sample=json.loads((ROOT/"frontend/example.json").read_bytes())

@pytest.fixture(scope="module")
def indexed(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(store,"DIRECTORY",tmp_path_factory.mktemp("conversation")/"db")
        r=client.post("/ai/index",json=dict(**sample,polyglot=True))
        yield {"X-Index-Key":r.json()["key"]}

CASES={
    "greeting": ("Hi!", ["hi","HELLO!", " hey ", "Good morning", "Hello Arclyn","Good evening"]),
    "conversation": ("help",["How are you?", "Thank you", "Thanks"]),
    "help": ("Search",["Help me","How do I use Arclyn?", "What can you do?","How should I start?", "Who are you?", "What is Arclyn?"]),
    "overview": ("8 parsed",["Explain this repository","What does this project do?", "Describe this codebase", "Summarize this repository.","Walk me through the repo","Project overview","Explain this repositry"]),
    "architecture": ("Static architecture",["Show available architecture information", "What are the main components?", "Explain the architecture of this project.", "How is this project structured?", "Show the entry points","project structure"]),
    "improvements": ("Review",["What changes should I make?", "what chages should i do","What changes should I do","How can I improve this project?", "Which files should I review first?", "Suggest improvements","Give me recommendations", "What should I fix?", "What are the architectural weaknesses?", "How do I imporve this repository?"]),
    "refactoring": ("cyclomatic",["What should I refactor?","Identify possible refactoring opportunities.","Refactoring suggestions"]),
    "complexity": ("cyclomatic",["Show the most complex functions.","What are the most complex functions?", "Complexity ranking","show complex functions"]),
    "quality": ("BUG001",["What code quality issues are present?", "Quality findings", "Show warnings"]),
    "languages": ("python",["List detected languages.","What languages are used?", "Show language distribution"]),
    "dependencies": ("static links",["Are there circular dependencies?", "Which modules are highly connected?", "Show coupling", "Show incoming dependencies"]),
    "tests": ("verify",["What tests should I add?", "Test suggestions","Suggest tests", "Show test cases"]),
    "risk": ("uncalibrated",["Explain experimental risk","Show risk ranking"]),
    "coverage": ("runtime",["What are the limitations of this analysis?", "Parsing coverage","Show skipped files"]),
    "comparison": ("second revision",["Compare revisions","Compare two versions"]),
    "file": ("orders.py",["Explain orders.py", "Describe ./orders.py"]),
    "graph": ("CALLS",["What changes if I change place_order?", "What depends on place_order?"]),
    "definition": ("coupon",["What does discount return?"]),
    "absent": ("verify", ["Where is OAuth authentication implemented?", "Where is missing_xyz defined?", "Explain nonexistent.py"]),
}

def ask(h,q,**opts):
    resp=client.post("/ai/ask",headers=h,json=dict(question=q,routing="deterministic",**opts))
    assert resp.status_code==200,resp.text[:120]
    return resp.json()

def test_properties(indexed):
    rows=[]
    for intent,(expected,questions) in CASES.items():
        for q in questions:
            t=ask(indexed,q)
            spans=t["sources"]
            valid=all(1<=n<=len(spans) for n in t["citations"])
            for s in spans:
                p=client.get("/ai/source/"+str(s["id"]),headers=indexed).json()
                valid &= all(s[k]==p[k] for k in s)
            absent=intent=="absent"
            supported=intent not in {"greeting","conversation","help","comparison","risk","absent"}
            passed=(t["status"]==("insufficient" if absent else "found") and (absent or t["intent"]==intent)
                    and expected.lower() in t["answer"].lower() and valid and (not supported or bool(t["citations"])))
            rows.append(dict(question=q,expected_intent=intent,expected_text=expected,intent=t["intent"],status=t["status"],
                             answer=t["answer"],sources=spans,valid_locations=valid,citations=t["citations"],requires_citations=supported,
                             latency_ms=t["metadata"]["total_ms"],passed=passed))
    if os.getenv("ARCLYN_EVAL")=="1":
        (ROOT/"artifacts/runs").mkdir(exist_ok=True, parents=True)
        (ROOT/"artifacts/runs/answers.json").write_text(json.dumps(rows,indent=2,ensure_ascii=False),encoding="utf8")
    assert not [(r["question"],r["intent"],r["status"]) for r in rows if not r["passed"]], [r["question"] for r in rows if not r["passed"]]

def test_scoped_and_followups(indexed):
    assert "orders.py" in ask(indexed,"Explain the selected file",path="orders.py")["answer"]
    assert "discount" in ask(indexed,"What does discount return?")["answer"]
    for q in ["Explain that further","Which file contains it?", "Show me the function","How can I improve it?", "Write a test for that","Can you give an example?"]:
        t=ask(indexed,q)
        assert t["sources"][0]["symbol"]=="discount",q
    chat=client.post("/ai/conversation",headers=indexed).json()["conversation"]
    assert not ask(indexed,"Which file contains it?",conversation=chat)["sources"]

@pytest.mark.parametrize("q",["Write a Python function","Explain a JavaScript concept","Generate a unit test","Explain this error","Write a simple Java class","Explain a C pointer","Generate a TypeScript interface"])
def test_general_route(q):
    result=routes.temporary(routes.TemporaryQuestion(question=q))
    assert result["scope"]=="general" and not result["evidence"] and not result["static"]
    assert "repository" in messages(q,result)[0]["content"]

def test_no_search_for_greetings(indexed,monkeypatch):
    monkeypatch.setattr(Concepts,"encode",lambda *a,**k:pytest.fail("unexpected encoding"))
    assert ask(indexed,"Hi")["metadata"]["retrieval_used"] is False
    t=json.loads(client.post("/ai/general",json={"question":"Hello"}).text.splitlines()[-1])
    assert t["model"]=="static" and not t["sources"] and not t["metadata"]["generation_model"]

def test_temporary_file(indexed):
    before=client.get("/ai/conversation",headers=indexed).json()
    r=client.post("/ai/general",json={"question":"Explain this file","attachment":{"path":"unique.py","source":"def foo(): return 8"}})
    answer=json.loads(r.text.splitlines()[-1])
    assert "foo" in answer["answer"]
    assert before==client.get("/ai/conversation",headers=indexed).json()
    assert client.post("/ai/general",json={"question":"Hello","snapshot":"0"*40}).status_code==422

def test_busy(indexed):
    from threading import BoundedSemaphore
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(routes,"LIMIT",BoundedSemaphore(0))
        assert client.post("/ai/ask",headers=indexed,json={"question":"hello"}).status_code==429


def test_keyword_graph_follow_up_preserves_direct_callers(indexed):
    ask(indexed,"Who calls place_order?",mode="keyword")
    turn=ask(indexed,"What depends on it?",mode="keyword")
    assert "api.submit CALLS" in turn["answer"] and "test_checkout CALLS" in turn["answer"]


def test_export_matrix(indexed):
    from zipfile import ZipFile
    import io
    prior=client.post("/ai/index",json=dict(files=[{"path":"orders.py","source":"def place_order(): return 0"}],polyglot=True)).json()
    node=client.get("/ai/snapshot",headers=indexed).json()["nodes"][0]["id"]
    results=[]
    ask(indexed,"Hello")
    for section in "complete architecture graph dependencies quality risk impact tests languages performance security intelligence conversation comparison".split():
        for ext,mime in {"json":"application/json","zip":"application/zip","csv":"text/csv","md":"text/markdown"}.items():
            h=dict(indexed)
            if section=="comparison":
                h["X-Previous-Key"]=prior["key"]
            r=client.get("/ai/reports/"+section,params=dict(node=node,format=ext,download=True),headers=h)
            assert r.status_code==200, (section,ext,r.text[:120])
            assert r.headers["content-type"].startswith(mime)
            assert r.headers["content-disposition"].endswith("."+ext+'"')
            assert r.content and not any(k.encode() in r.content for k in h.values())
            if ext=="json":
                assert r.json()
            elif ext=="zip":
                with ZipFile(io.BytesIO(r.content)) as archive:
                    assert archive.testzip() is None and len(archive.namelist())==3
                    for name in archive.namelist():
                        raw=archive.read(name)
                        assert raw and not any(k.encode() in raw for k in h.values())
            elif ext=="md":
                assert r.text.startswith("# codegraph")
            else:
                assert '"field"' in r.text
            results.append(dict(section=section,format=ext,size=len(r.content),mime=mime))
    if os.getenv("ARCLYN_EVAL"):
        (ROOT/"artifacts/runs").mkdir(exist_ok=True, parents=True)
        (ROOT/"artifacts/runs/exports.json").write_text(json.dumps(results,indent=2))


def test_c_conditional_initializer_reports_partial_analysis():
    pytest.importorskip("tree_sitter_c")
    text = "static struct entry slots[] = {\n  {1, 2},\n#ifdef FEATURE\n  {3, 4},\n#endif\n  {0, 0}\n};\n"
    response=client.post("/workspace",json={"polyglot":True,"files":[
        {"path":"good.py","source":"def f(): return 1"},
        {"path":"slots.c","source":text}]})
    assert response.status_code==200
    result=response.json()
    assert result["metrics"]["successful_files"]==1 and result["metrics"]["failed_files"]==1
    failure=next(f for f in result["files"] if f["path"]=="slots.c")
    assert "Preprocessor directive" in str(failure["error"])


def test_overlapping_health_probe_reserves_work_capacity(indexed):
    from backend.app.assistant import services
    assert services.PROBE_LIMIT.acquire(blocking=False)
    try:
        r=client.get("/ai/capabilities?probe=true")
        assert r.status_code==429 and "already running" in r.json()["detail"]
        assert ask(indexed,"Hi")["intent"]=="greeting"
    finally:
        services.PROBE_LIMIT.release()
