"""Checks for the research protocol. Fixture arrays are only unit-test inputs."""
import json

import networkx as nx
import numpy as np
import pytest

from backend.app.ml import registry
from backend.app.ml.acquire import ROOT, digest
from backend.app.ml.additional import baseline
from backend.app.ml.export import export
from backend.app.ml.features import graph_context
from backend.app.ml.holdout import audit
from backend.app.ml.prediction import LOWER_FP_THRESHOLD, REFERENCE_VERSION
from backend.app.ml.protocol import families, fit, operating_point, training_indices
from backend.app.ml.snapshots import changes
from backend.app.ml.study import disjoint


@pytest.mark.parametrize("study", ["szz", "snapshot"])
def test_frozen_evidence(study):
    assert baseline()["model_version"] == REFERENCE_VERSION
    raw = (ROOT / "docs" / f"{study}-selection.json").read_bytes()
    data = json.loads(raw)
    report = json.loads((ROOT / "docs" / f"{study}-evaluation.json").read_bytes())
    assert report["selection_hash"] == digest(raw)
    partitions = [data["train"], data["validation"], report["holdout"]]
    assert sum(len(p["repositories"]) for p in partitions) == len(
        set().union(*(p["repositories"] for p in partitions)))
    assert all(a["last"] < b["first"] for a, b in zip(partitions, partitions[1:]))
    assert report["winner"] == data["winner"]
    for tag, candidate in data["choices"].items():
        assert candidate["validation"]["threshold"] == report["comparison"][tag]["threshold"]
    if study == "szz":
        assert data["threshold_only_validation"]["threshold"] == LOWER_FP_THRESHOLD
    else:
        pins = json.loads((ROOT / "datasets" / "snapshot-pins.json").read_bytes())
        assert pins == {split: {slug: record["pins"] for slug, record in group.items()}
                        for split, group in report["cohorts"].items()}


def test_disjoint_checks_groups_and_removes_identical_trees():
    r = dict(repo="one", path="f.py", ast="abc", commit="a", split="train")
    t = dict(r, repo="two", commit="b", split="test")
    assert disjoint([t], [r]) == []
    for k in ("repo", "commit"):
        with pytest.raises(ValueError):
            disjoint([dict(t, **{k: r[k]})], [r])
    with pytest.raises(ValueError):
        disjoint([dict(r, ast="def")], [r])


def test_constant_scores_and_ties():
    y = np.array([0, 0, 0, 1])
    result = audit(y, np.full(4, 0.2), .5)
    assert result["average_precision"] == .25
    assert result["pr_auc"] == .625
    assert result["roc_auc"] == result["balanced_accuracy"] == .5
    assert result["ece10"] == pytest.approx(.05)
    scores = np.array([.6, .6, .1, .7])
    assert operating_point(y, scores, .5) == .7
    assert operating_point(y, np.full(4, .2)) > .2
    assert operating_point(y, np.array([.9, .6, .6, .1]), .4) > .9
    assert audit(y, scores, .6)["confusion"] == [[1, 2], [0, 1]]


def test_past_window_and_corrective_deletions():
    text = ("@@9 fix old\n3\t4\ta.py\n@@10 fix crash\n2\t1\ta.py\n"
            "@@11 prefix change\n1\t1\ta.py\n@@12 bugfix\n1\t0\ta.py\n"
            "@@13 fixes future issue\n0\t10\ta.py\n")
    assert changes(text, 10, 13) == {"a.py": [4, 2, 3, 1, 0]}
    assert changes(text, 13, 14)["a.py"][1:4] == [10, 1, 1]


def test_graph_projection_counts_distinct_neighbors():
    g = nx.MultiDiGraph()
    for node in "abc":
        g.add_node(node, path=node, node_type="Module")
    for a, b in ("ab", "ab", "ba", "ca", "aa"):
        g.add_edge(a, b, relationship="DEPENDS_ON")
    g.add_edge("a", "c", relationship="CALLS")
    assert graph_context(g, False)["a"] == dict(
        in_degree=2, out_degree=1, coupling=2, degree_centrality=1.5)
    assert graph_context(g, True) == {}


def test_oversampling_and_extra_trees_export():
    x = np.arange(90).reshape(30, 3)
    y = np.array([0] * 16 + [1] * 8 + [0] * 6)
    ix = training_indices(y[:24], "resample")
    assert ix.max() < 24 and np.bincount(y[ix]).tolist() == [16, 16]
    assert (training_indices(y[:24], "resample") == ix).all()
    model, cols = fit(x[:24], y[:24], families()["extra"][0],
                      dict(mode="resample", params={"max_depth": 5}))
    assert len(cols) == 3
    state = export(model, "extra", x[:24], ["a", "b", "c"])
    np.testing.assert_allclose(model.predict_proba(x[24:])[:, 1],
                               [registry.score(state, row) for row in x[24:]])
    with pytest.raises(ValueError):
        registry.validate_bundle(dict(state, threshold=.5, validated=True))
