from __future__ import annotations

import ast
from typing import Any

import networkx as nx
import pytest
from fastapi.testclient import TestClient

from backend.app.api import routes
from backend.app.analyzer.parser import analyze_source
from backend.app.graph.builder import GraphBuildLimits
from backend.app.main import app
from backend.app.quality.duplicates import aggregate_duplicate_candidates, duplicate_candidates
from backend.app.quality.engine import analyze_source_quality
from backend.app.quality.graph_aware import analyze_graph_quality
from backend.app.quality.models import QualityThresholds


client = TestClient(app)


def _rule_ids(result: dict[str, Any]) -> set[str]:
    return {finding["rule_id"] for finding in result["findings"]}


def test_complexity_bug_patterns_and_deterministic_findings() -> None:
    source = """\
import math

def work(list, a, b, c, d, values=[]):
    if a:
        if b and c:
            return 1
    return 0
    return 2
"""
    payload = {
        "source_code": source,
        "categories": ["quality", "bug"],
        "thresholds": {
            "max_cyclomatic_complexity": 2,
            "max_cognitive_complexity": 2,
            "max_parameters": 4,
            "max_nesting_depth": 1,
        },
    }
    response = client.post("/analyze/quality/source", json=payload)
    assert response.status_code == 200
    result = response.json()
    assert result["file_metrics"]["function_count"] == 1
    function = result["file_metrics"]["functions"][0]
    assert function["cyclomatic_complexity"] == 4
    assert function["cognitive_complexity"] == 5
    assert function["max_nesting_depth"] == 2
    assert {
        "CQ101",
        "CQ102",
        "CQ104",
        "CQ105",
        "BUG001",
        "BUG005",
        "BUG006",
        "BUG009",
    }.issubset(_rule_ids(result))
    repeated = client.post("/analyze/quality/source", json=payload).json()
    assert result["findings"] == repeated["findings"]


def test_bug_detectors_cover_duplicate_keys_exceptions_and_unreachable_code() -> None:
    result = analyze_source_quality(
        """\
def broken():
    values = {1: "first", True: "second"}
    try:
        return values
        print("unreachable")
    except:
        pass
""",
        categories=["bug"],
    )
    rule_ids = _rule_ids(result)
    assert {"BUG002", "BUG003", "BUG004", "BUG006"}.issubset(rule_ids)


def test_security_rules_detect_candidates_and_redact_credential_values() -> None:
    credential = "ghp_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKL"
    result = analyze_source_quality(
        f"""\
import hashlib
import pickle
import requests
import subprocess
import tempfile
import yaml

API_TOKEN = "{credential}"

def verify_password(password):
    hashlib.md5(password.encode())

def handle(cursor, user, filename):
    cursor.execute(f"SELECT * FROM users WHERE name = {{user}}")
    subprocess.run("echo unsafe", shell=True)
    eval(user)
    pickle.loads(user)
    yaml.load(user)
    tempfile.mktemp()
    requests.get("https://example.invalid", verify=False)
    open(filename)
""",
        categories=["security"],
    )
    rule_ids = _rule_ids(result)
    assert {
        "SEC101", "SEC102", "SEC103", "SEC104", "SEC105",
        "SEC106", "SEC107", "SEC108", "SEC109", "SEC110",
    }.issubset(rule_ids)
    serialized = str(result)
    assert credential not in serialized
    assert "[REDACTED]" in serialized


def test_security_safe_forms_and_low_risk_hash_do_not_trigger() -> None:
    result = analyze_source_quality(
        """\
import hashlib
import requests
import subprocess
import yaml

def cache_key(value):
    return hashlib.md5(value.encode())

def safe(data):
    yaml.safe_load(data)
    subprocess.run(["echo", "ok"], shell=False)
    requests.get("https://example.invalid", verify=True)
""",
        categories=["security"],
    )
    assert result["findings"] == []


def test_duplicate_ast_detection_exact_and_normalized_across_files() -> None:
    thresholds = QualityThresholds(min_duplicate_lines=5)
    candidates = []
    for path, source in (
        ("pkg/first.py", "def first(value):\n    total = value + 1\n    return total\n"),
        ("pkg/second.py", "def second(value):\n    total = value + 1\n    return total\n"),
        ("pkg/third.py", "def third(number):\n    result = number + 1\n    return result\n"),
    ):
        candidates.extend(duplicate_candidates(ast.parse(source), path, thresholds, _budget()))
    groups = aggregate_duplicate_candidates(candidates)
    assert len(groups) == 1
    assert groups[0]["kind"] == "normalized_ast"
    assert groups[0]["member_count"] == 3
    assert "normalized_fingerprint" not in str(groups)


def test_graph_aware_cycles_coupling_unused_candidates_and_truncation() -> None:
    graph = nx.MultiDiGraph()
    graph.add_node("a", node_type="Module", qualified_name="pkg.a", path="pkg/a.py", line=1)
    graph.add_node("b", node_type="Module", qualified_name="pkg.b", path="pkg/b.py", line=1)
    graph.add_node(
        "f",
        node_type="Function",
        qualified_name="pkg.a._unused",
        path="pkg/a.py",
        line=3,
    )
    graph.add_edge("a", "b", relationship="DEPENDS_ON")
    graph.add_edge("b", "a", relationship="DEPENDS_ON")
    graph.add_edge("a", "f", relationship="DEFINES")
    metrics = {"circular_dependency_groups": [["pkg.a", "pkg.b"]]}
    thresholds = QualityThresholds(max_module_dependencies=0, max_incoming_dependencies=0)
    graph_info, findings = analyze_graph_quality(
        graph,
        {"truncation_reasons": [], "diagnostics_truncated": False},
        metrics,
        thresholds,
        [
            {"file_path": "pkg/a.py"},
            {"file_path": "pkg/a.py"},
            {"file_path": "pkg/b.py"},
        ],
    )
    rules = {finding.rule_id for finding in findings}
    assert {"CQG101", "CQG102", "CQG103", "CQG104", "CQG105"}.issubset(rules)
    assert graph_info["unused_symbol_analysis_status"] == "static_candidate_analysis"

    limited_info, limited_findings = analyze_graph_quality(
        graph,
        {"truncation_reasons": ["max_graph_nodes"], "diagnostics_truncated": False},
        metrics,
        thresholds,
        [],
    )
    assert limited_info["unused_symbol_analysis_status"] == "skipped_graph_truncated"
    assert not any(finding.rule_id == "CQG104" for finding in limited_findings)


def test_source_quality_limits_filters_and_validation() -> None:
    oversized_ast_source = "\n".join(f"value_{index} = {index}" for index in range(600))
    limited = analyze_source_quality(
        oversized_ast_source,
        max_ast_nodes=1000,
        categories=["quality"],
    )
    assert limited["analysis_coverage"]["status"] == "incomplete"
    assert limited["analysis_coverage"]["analyzer_errors"][0]["analyzer"] == "ast_preflight"

    response = client.post(
        "/analyze/quality/source",
        json={
            "source_code": "def f():\n    eval('1')\n    subprocess.run('x', shell=True)\n",
            "categories": ["security"],
            "minimum_severity": "High",
            "max_findings": 1,
        },
    )
    assert response.status_code == 200
    assert response.json()["analysis_coverage"]["findings_returned"] <= 1
    assert client.post(
        "/analyze/quality/source",
        json={"source_code": "x = 1", "filename": "../outside.py"},
    ).status_code == 422
    assert client.post(
        "/analyze/quality/source",
        json={"source_code": "def invalid(:\n"},
    ).status_code == 422


def test_repository_quality_endpoint_reuses_ingestion_and_returns_bounded_report(monkeypatch) -> None:
    calls = {"count": 0}
    source = 'PASSWORD = "super-secret-value-9283"\n'
    repo = {
        "owner": "example",
        "name": "sample",
        "url": "https://github.com/example/sample",
        "commit_sha": "a" * 40,
    }

    def fake_analyze_repository(*args, file_analysis_callback=None, **kwargs):
        calls["count"] += 1
        tree = ast.parse(source)
        parsed = analyze_source(source, "sample.py")
        parsed.update(
            {
                "path": "sample.py",
                "module": "sample",
                "kind": "python",
                "hash": "b" * 64,
                "size": len(source),
                "status": "success",
            }
        )
        if file_analysis_callback:
            parsed["quality_analysis"] = file_analysis_callback(
                source, tree, parsed, "sample.py"
            )
        return {
            "repository": repo,
            "analysis": {"duration_ms": 1.0},
            "metrics": {
                "analyzed_python_files": 1,
                "successful_files": 1,
                "skipped_files": 0,
            },
            "files": [parsed],
            "skipped": [],
        }

    monkeypatch.setattr(routes, "analyze_repository", fake_analyze_repository)
    response = client.post(
        "/analyze/quality",
        json={
            "repository_url": "https://github.com/example/sample",
            "categories": ["security"],
            "max_findings": 1,
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert calls["count"] == 1
    assert result["repository"]["name"] == "sample"
    assert result["metrics"]["returned_findings"] <= 1
    assert "super-secret-value-9283" not in response.text


def _budget():
    from backend.app.quality.models import AnalysisBudget

    return AnalysisBudget(timeout_seconds=30)
