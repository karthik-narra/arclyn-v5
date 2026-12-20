"""Fixed expectations, temporary indexes, no retrieval of external data."""
import json
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.assistant import store

client = TestClient(app,base_url="http://localhost")
sample = json.loads((root/"frontend/example.json").read_bytes())
fixture = json.loads((root/"tests/final_cases.json").read_bytes())["sources"]
cases = [
    ("Hi.", "Hi!", False),
    ("How are you?", "Arclyn", False),
    ("What can you do?", "Search", False),
    ("Explain this repository.", "8 parsed", True),
    ("How do these modules interact?", "Static architecture", True),
    ("How do the components fit together?", "Static architecture", True),
    ("Who calls place_order?", "submit", True),
    ("What depends on it?", "submit", True),
    ("What depends on place_order?", "submit", True),
    ("What changes should I make?", "Review", True),
    ("Suggest tests for this repository.", "verify", True),
    ("Recommend integration tests for our application", "Integration check", True),
    ("Where is missing_xyz defined?", None, False),
    ("Where is OAuth authentication implemented?", None, False),
]
extra = [
    ("Who calls net_price?", "checkout_total", True),
    ("What does net_price return?", "discount", True),
    ("How are these modules connected?", "Static architecture", True),
    ("Which languages are used?", "python", True),
    ("Explain never_present.py", None, False)
]
rows = []
with tempfile.TemporaryDirectory() as temp:
    store.DIRECTORY = Path(temp)/"db"
    for name,body,questions in (("sample",sample,cases),("final_cases",{"files":[dict(path=k,source=v) for k,v in fixture.items()]},extra)):
        result=client.post("/workspace",json=dict(**body,polyglot=True)).json()
        index=client.post("/ai/index",json=dict(**body,polyglot=True)).json()
        h={"X-Index-Key":index["key"]}
        print(name, result["metrics"],len(result["nodes"]),len(result["edges"]),index["chunks"])
        for question,expected,evidence in questions:
            t=client.post("/ai/ask",headers=h,json=dict(question=question,routing="deterministic")).json()
            valid=all(1<=i<=len(t["sources"]) for i in t["citations"])
            for span in t["sources"]:
                source=client.get("/ai/source/"+str(span["id"]),headers=h).json()
                valid &= all(source[k]==v for k,v in span.items()) and source["snapshot"]==index["snapshot"] and 1<=span["start"]<=span["end"]
            ok=(t["status"]=="insufficient" if not expected else
                t["status"]=="found" and expected.casefold() in t["answer"].casefold())
            ok &= valid and (bool(t["citations"]) if evidence else not t["citations"])
            rows.append(dict(fixture=name,question=question,expected=expected or "abstain",status=t["status"],
                answer=t["answer"][:400],intent=t["intent"],citations=len(t["citations"]),valid=valid,passed=ok,
                timing={k:v for k,v in t["metadata"].items() if k.endswith("_ms")}))
            if not ok:
                print("Check",question,t["status"],t["answer"][:160])
        if name=="sample":
            evidence_summary=dict(metrics=result["metrics"],nodes=len(result["nodes"]),relationships=len(result["edges"]),chunks=index["chunks"])
            doc=client.get("/ai/reports/complete?format=pdf",headers=h)
            assert doc.content.startswith(b"%PDF-")
            print("PDF bytes",len(doc.content))
    evidence_summary.update(cases=rows,passed=sum(r["passed"] for r in rows))
    print(evidence_summary["passed"],"/",len(rows))
    (root/"artifacts/runs").mkdir(parents=True, exist_ok=True)
    (root/"artifacts/runs/evaluation.json").write_text(json.dumps(evidence_summary,indent=2))
