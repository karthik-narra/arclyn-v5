"""Controlled fixtures only. No network access or real benchmark required."""
import ast
from copy import deepcopy
from datetime import datetime, timezone

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app.analyzer.parser import analyze_parsed_source
from backend.app.main import app
from backend.app.ml import prediction, registry
from backend.app.ml.acquire import verified
from backend.app.ml.dataset import candidate, check, partition
from backend.app.ml.evaluation import evaluate, threshold
from backend.app.ml.export import export
from backend.app.ml.features import NAMES, extract, validate
from backend.app.ml.preprocessing import arrays
from backend.app.ml.train import candidates, fit_family, prediction as portable_prediction

client = TestClient(app)
body = {"repository_url": "https://github.com/example/package"}


def fixtures():
    rows = []
    for repo in ("alpha", "beta", "gamma", "core", "airflow"):
        year = {"core": 2021, "airflow": 2022}.get(repo, 2017)
        for i in range(24):
            label = i % 2
            name = f"{repo}-{i}"
            values = {k: 1.0 for k in NAMES}
            values.update(code_lines=10 + label * 40 + i, classes=None if i == 0 else i)
            rows.append(dict(repo=repo, path=name + ".py", label=label,
                             split=partition(repo, year), at=f"{year}-01-01",
                             ast=name, commit=name, features=values))
    return rows


def test_dataset_contract_and_group_time_split():
    rows = fixtures()
    check(rows)
    assert partition("core", 2017) is None
    assert partition("airflow", 2017) is None
    assert partition("gamma", 2022) is None
    assert [partition(r["repo"], int(r["at"][:4])) for r in rows] == [r["split"] for r in rows]
    for key, bad in (("repo", "alpha"), ("ast", rows[0]["ast"]), ("commit", rows[0]["commit"]),
                     ("label", 2), ("at", "2018-01-01")):
        altered = deepcopy(rows)
        altered[-1][key] = bad
        with pytest.raises(ValueError):
            check(altered)
    with pytest.raises(ValueError):
        validate({**rows[0]["features"], "bug_label": 1})
    with pytest.raises(ValueError):
        validate({**rows[0]["features"], "calls": float("inf")})


def test_missing_input_and_independent_line_labels():
    row = dict(repo="alpha", commit="a" * 40, filepath="pkg\\a.py",
               content=b"def a():\n    pass\n", lines=[1],
               datetime=datetime(2018, 1, 1, tzinfo=timezone.utc))
    assert candidate(row, "random/val")["label"] == 1
    assert candidate(dict(row, lines=[]), "random/val")["label"] == 0
    for change in (dict(lines=None), dict(lines=[0]), dict(lines=[3]), dict(filepath="../x.py"),
                   dict(content=None), dict(content=b"\0"), dict(commit="abc")):
        with pytest.raises(ValueError):
            candidate(dict(row, **change), "random/val")


def test_member_digest_is_pinned(tmp_path, monkeypatch):
    from backend.app.ml import acquire
    monkeypatch.setattr(acquire, "DATA", tmp_path)
    (tmp_path / "random-val.parquet").write_bytes(b"not parquet")
    with pytest.raises(ValueError):
        verified("random/val")


def test_zip_member_bounds_and_integrity(monkeypatch):
    import io
    import zipfile
    from backend.app.ml import acquire

    stream = io.BytesIO()
    payload = b"PAR1" + b"x" * 128 + b"PAR1"
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("member", payload)
    with zipfile.ZipFile(stream) as archive:
        info = archive.getinfo("member")
    monkeypatch.setattr(acquire, "fetch", lambda start, length: stream.getvalue()[:length])
    assert acquire.member(info) == payload
    info.CRC ^= 1
    with pytest.raises(ValueError, match="corrupt"):
        acquire.member(info)
    info.file_size = 50_000_001
    with pytest.raises(ValueError, match="unsupported"):
        acquire.member(info)


def file_record(path="src/demo.py"):
    source = "import sys\nclass A:\n    def foo(self, x):\n        if x:\n            print(sys.version)\n"
    tree = ast.parse(source, type_comments=True)
    record = analyze_parsed_source(source, path, tree)
    record.update(path=path, status="success", kind="python",
                  quality_analysis=extract(source, tree, record, path))
    return record


def test_shared_feature_counts_and_order():
    data = file_record()["quality_analysis"]["features"]
    assert validate(data)[:11] == [5, 0, 1, 1, 2, 1, 1, 2, 2, 1, 1]
    assert 0 <= data["maintainability"] <= 100
    assert validate(dict(reversed(list(data.items())))) == validate(data)


@pytest.mark.parametrize("family", ["logistic", "forest", "gradient", "xgboost"])
def test_fit_grouped_pipeline_and_numeric_export(family):
    training = arrays([r for r in fixtures() if r["split"] == "train"])
    fitted, cv, _ = fit_family(family, *candidates()[family], training)
    assert len(cv[0]["fold_ap"]) == 3
    assert fitted["median"].statistics_[NAMES.index("classes")] == 12
    model = export(fitted, family, training[0])
    scores = portable_prediction(fitted, model, training[0])
    assert scores[1] > scores[0]
    assert registry.score(model, [None] * len(NAMES)) == pytest.approx(registry.score(model, model["median"]))


def test_frozen_threshold_and_confusion_rates():
    y = np.array([0, 0, 1, 1])
    p = np.array([0.1, 0.6, 0.4, 0.9])
    assert threshold(y, p) == 0.4
    result = evaluate(y, p, 0.5)
    assert result["confusion"] == [[1, 1], [1, 1]]
    assert result["roc_auc"] == 0.75
    assert result["fpr"] == result["fnr"] == 0.5


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "KEY", tmp_path / "key")
    monkeypatch.setattr(registry, "ARTIFACT", tmp_path / "model.json")
    training = arrays([r for r in fixtures() if r["split"] == "train"])
    pipeline, _, _ = fit_family("logistic", *candidates()["logistic"], training)
    model = export(pipeline, "logistic", training[0])
    model.update(threshold=0.5, validated=True,
                 report=dict(model_version="fixture", trained_at="2020-01-01",
                             dataset=dict(sha256="a" * 64, partitions={}),
                             comparison={}, global_importance=[]))
    return model


def test_unavailable_invalid_and_tampered_model(local, monkeypatch):
    monkeypatch.setattr(prediction, "analyze_repository", lambda *a, **kw: pytest.fail("clone"))
    for url in ("/ml/model/info", "/ml/model/metrics"):
        assert client.get(url).status_code == 503
    assert client.post("/predict/defects", json=body).json()["detail"]["code"] == "model_unavailable"
    assert client.post("/predict/defects", json={"repository_url": "http://example.com"}).status_code == 422
    assert client.post("/predict/defects", json=dict(body, max_predictions=301)).status_code == 422
    with pytest.raises(ValueError):
        registry.save(dict(local, schema="unknown"))
    registry.save(local)
    assert registry.load() == local
    registry.ARTIFACT.write_bytes(registry.ARTIFACT.read_bytes() + b" ")
    assert client.get("/ml/model/info").status_code == 503


def test_prediction_explanations_one_pass_and_graph_truncation(local, monkeypatch):
    registry.save(local)
    assert client.get("/ml/model/info").json()["status"] == "experimental"
    assert client.get("/ml/model/metrics").status_code == 200
    calls = []
    records = [file_record("a.py"), file_record("b.py")]

    def ingest(*args, **kwargs):
        calls.append(kwargs["file_analysis_callback"])
        return dict(repository=dict(owner="example", name="package", commit_sha="a" * 40),
                    files=records, metrics=dict(failed_files=0, skipped_files=0))

    monkeypatch.setattr(prediction, "analyze_repository", ingest)
    response = client.post("/predict/defects", json=dict(body, max_predictions=1)).json()
    assert calls == [extract]
    assert response["predictions_truncated"] and response["scored_files"] == 2
    one = response["predictions"][0]
    assert one["graph_context"]["coupling"] == 0
    assert one["calibrated_probability"] is None
    assert sum(f["contribution"] for f in one["explanations"]) + one["reference_score"] == pytest.approx(one["score"])
    assert one["explanations"][0]["feature"] in NAMES
    assert one["warnings"]
    limited = client.post("/predict/defects", json=dict(body, max_graph_nodes=1)).json()
    assert limited["graph_status"] == "truncated"
    assert limited["predictions"][0]["score"] == one["score"]
    assert limited["predictions"][0]["graph_context"] is None
    def timed_out(*args):
        raise prediction.GraphAnalysisTimeoutError()

    monkeypatch.setattr(prediction, "build_knowledge_graph", timed_out)
    partial = client.post("/predict/defects", json=body).json()
    assert partial["graph_status"] == "timeout"
    assert partial["predictions"][0]["score"] == one["score"]
    records.clear()
    assert client.post("/predict/defects", json=body).status_code == 422


def test_threshold_option_is_versioned_and_leaves_scores_unchanged(local, monkeypatch):
    registry.save(local)
    opt = dict(body, operating_point="lower_false_positives")
    monkeypatch.setattr(prediction, "analyze_repository", lambda *a, **kw: pytest.fail("clone"))
    assert client.post("/predict/defects", json=dict(body, operating_point="custom")).status_code == 422
    response = client.post("/predict/defects", json=opt)
    assert response.status_code == 422 and response.json()["detail"]["code"] == "unsupported_operating_point"
    local.update(family="xgboost", threshold=.26744471959226485)
    local["report"]["model_version"] = prediction.REFERENCE_VERSION
    monkeypatch.setattr(registry, "load", lambda: local)
    monkeypatch.setattr(registry, "score", lambda *a: .4)
    monkeypatch.setattr(prediction, "analyze_repository", lambda *a, **kw: dict(
        repository=dict(owner="example", name="package", commit_sha="a" * 40),
        files=[file_record("a.py")], metrics=dict(failed_files=0, skipped_files=0)))
    original = client.post("/predict/defects", json=body).json()
    alternate = client.post("/predict/defects", json=opt).json()
    assert original["operating_point"] == "original"
    assert alternate["threshold"] == prediction.LOWER_FP_THRESHOLD
    assert [d["predictions"][0]["predicted_class"] for d in (original, alternate)] == [1, 0]
    assert all(d["predictions"][0]["score"] == .4 for d in (original, alternate))
