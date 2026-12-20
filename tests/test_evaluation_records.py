"""Check saved evaluations without fitting a model or requesting inference."""
import json
from statistics import mean

from fastapi.testclient import TestClient
import pytest

from backend.app.main import app
from scripts.grade_answers import DOCS, run


def test_real_answer_review_matches_locked_records():
    reviewed = run()
    assert reviewed == json.loads((DOCS / "answer-evaluation.json").read_bytes())
    client = TestClient(app, base_url="http://localhost")
    data = client.get("/ai/evaluation").json()
    assert data["answer-evaluation"] == reviewed
    assert "phase6-reliability" in data and "retrieval-results" in data
    for row in reviewed["models"].values():
        assert len(row["review"]) == row["generated"]
        assert row["valid_source_cards"] == row["generated"] * 5
        assert row["abstentions"] == 2 and row["ambiguity"]


@pytest.mark.parametrize("name", ["concepts-v1", "bge-small-en-v1.5-f16"])
def test_retrieval_macro_scores_and_denominators(name):
    result = json.loads((DOCS / "retrieval-results.json").read_bytes())[name]
    for mode in ("hybrid", "keyword", "semantic"):
        rows = result[mode]["individual"]
        assert len(rows) == 12
        for metric, value in result[mode]["mean"].items():
            assert all(0 <= r[metric] <= 1 for r in rows)
            assert round(mean(r[metric] for r in rows), 4) == value
        for row in rows:
            assert row["recall1"] <= row["recall5"] <= row["recall10"]
            assert row["recall5"] <= row["hit5"]
