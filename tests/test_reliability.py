import json
from pathlib import Path

import numpy as np
import pytest

from backend.app.ml.reliability import measure


def test_review_budget_tie():
    y = np.array([0, 1] * 20)
    result = measure(y, np.full(len(y), 0.3), .5)
    assert result["precision_at_k"] == result["recall_at_k"] == .5
    assert result["confusion"] == [[20, 0], [20, 0]]
    assert result["mcc"] == 0
    assert result["ece10"] == pytest.approx(.2)


def test_development_profiles_and_metrics():
    docs = Path(__file__).resolve().parents[1] / "docs"
    data = json.loads((docs.parent / "artifacts/evaluations/phase6-reliability.json").read_bytes())
    for name in ("szz", "snapshot"):
        src = data[name]
        frozen = json.loads((docs / f"{name}-selection.json").read_bytes())
        for key in ("train", "validation"):
            assert src[key] == frozen[key]
        assert not set(src["train"]["repositories"]) & set(src["validation"]["repositories"])
        for model in src["models"].values():
            check = model["validation"]
            assert sum(r["rows"] for r in model["by_repository"].values()) == check["rows"]
            (tn, fp), (fn, tp) = check["confusion"]
            assert check["fpr"] == pytest.approx(fp / (fp + tn))
            assert check["fnr"] == pytest.approx(fn / (tp + fn))
