from scripts.benchmark import fixture, store, Concepts, retrieve
from backend.app.assistant.router import route
import pytest


@pytest.fixture(scope="module")
def index():
    report,parts = fixture()
    return store.build(report,parts,Concepts())


@pytest.mark.parametrize("q,expected",[
    ("What does discount return?","amount > 5000"),
    ("How many Python files are indexed?","11 indexed Python files"),
    ("What does orders.py import?","from pricing import"),
    ("What changes if I change place_order?","CALLS"),
    ("Suggest tests for discount","amount > 5000"),
    ("What quality issues are present?","BUG001"),
    ("Explain the architecture","Static architecture"),
])
def test_facts(index,q,expected):
    r = retrieve(index,q)
    route(index,q,r,5)
    assert expected in r["static"]
    assert "[1]" in r["static"] or "[2]" in r["static"]


def test_missing_and_reasoning(index):
    q="Why does missing_xyz use discount?"
    r=retrieve(index,q)
    route(index,q,r,5)
    assert r["status"]=="insufficient"
    q="Explain discount"
    r=retrieve(index,q)
    route(index,q,r,5)
    assert r["static"] is None and "coupon" in r["facts"] and r["intent"]=="reason"


@pytest.mark.parametrize("field",["end","text","snapshot","path","symbol","node","id"])
def test_reject_invalid_evidence(index,field):
    q = "Explain discount"
    result = retrieve(index,q)
    result["evidence"][0][field] = 9000 if field=="end" else "wrong"
    route(index,q,result,5)
    assert result["status"]=="insufficient" and not result["evidence"]


def test_review_records():
    import json
    from scripts.review20 import run, ROOT
    scores = run()
    assert scores==json.loads((ROOT/"artifacts/evaluations/phase20-review.json").read_bytes())
    for score in scores.values():
        assert len(score["records"])==19 and score["abstentions"]==4
        assert all(0<=r["supported"]<=r["citations"] for r in score["records"])
