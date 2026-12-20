from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import networkx as nx
import pytest
from fastapi.testclient import TestClient

from backend.app.api import routes as route_module
from backend.app.analyzer.parser import analyze_source
from backend.app.graph.algorithms import analyze_graph
from backend.app.graph.builder import GraphBuildLimits, build_knowledge_graph
from backend.app.graph.queries import execute_query
from backend.app.main import app
from backend.app.quality.engine import analyze_source_quality
from backend.app.quality.models import QualityThresholds
from backend.app import repository_analysis as repository_analysis_module
from backend.app.repository import (
    DiscoveryResult,
    DiscoveredFile,
    RepositoryInfo,
    RepositoryTimeoutError,
    discover_files,
)
from backend.app.repository_analysis import analyze_repository
from backend.app.redaction import redact_analysis_payload, redact_sensitive_text


REPOSITORY = {
    "owner": "audit",
    "name": "fixture",
    "url": "https://github.com/audit/fixture.git",
    "commit_sha": "a" * 40,
}


def _file(path: str, source: str) -> dict[str, Any]:
    result = analyze_source(source, path)
    result.update(
        path=path,
        module=path[:-3].replace("/", ".").replace(".__init__", ""),
        kind="python",
        hash="b" * 64,
        size=len(source),
        status="success",
    )
    return result


def test_complexity_method_scope_receivers_and_high_complexity_filter() -> None:
    result = analyze_source_quality(
        """\
class Widget:
    def outer(self, first, second):
        def inner(self, cls, first, second):
            return first
        return inner(first)

    @staticmethod
    def static(self, value):
        return value

    def keyword_only(*, self, value):
        return value

def regular(self, value):
    return value
""",
        categories=["quality"],
        thresholds=QualityThresholds(
            max_parameters=1,
            max_cyclomatic_complexity=1,
        ),
    )
    functions = {
        function["qualified_name"]: function
        for function in result["file_metrics"]["functions"]
    }

    assert functions["Widget.outer"]["kind"] == "method"
    assert functions["Widget.outer"]["parameter_count"] == 2
    assert functions["Widget.outer.inner"]["kind"] == "function"
    assert functions["Widget.outer.inner"]["parameter_count"] == 4
    assert functions["Widget.static"]["parameter_count"] == 2
    assert functions["Widget.keyword_only"]["parameter_count"] == 2
    assert functions["regular"]["parameter_count"] == 2
    assert result["file_metrics"]["function_count"] == 5

    from backend.app.quality.complexity import complexity_summary

    summary = complexity_summary(
        [
            {
                "file_path": "sample.py",
                "maintainability_index": 80,
                "functions": [
                    {
                        "qualified_name": "ordinary",
                        "start_line": 1,
                        "cyclomatic_complexity": 1,
                        "cognitive_complexity": 0,
                    },
                    {
                        "qualified_name": "complex",
                        "start_line": 2,
                        "cyclomatic_complexity": 4,
                        "cognitive_complexity": 3,
                    },
                ],
            }
        ],
        max_cyclomatic_complexity=2,
    )
    assert [item["qualified_name"] for item in summary["high_complexity_functions"]] == [
        "complex"
    ]


def test_utf8_bom_and_invalid_unicode_source_handling() -> None:
    assert analyze_source("\ufeffvalue = 1\n")["statistics"]["code_lines"] == 1
    client = TestClient(app)
    invalid_unicode_json = b"""{"source_code":"value = '\\ud800'\\n"}"""
    regular = client.post(
        "/analyze",
        content=invalid_unicode_json,
        headers={"content-type": "application/json"},
    )
    quality = client.post(
        "/analyze/quality/source",
        content=invalid_unicode_json,
        headers={"content-type": "application/json"},
    )
    assert regular.status_code == 422
    assert quality.status_code == 422
    for response in (regular, quality):
        assert "\ud800" not in response.text
        assert "input" not in response.json()["detail"][0]


def test_unused_imports_respect_function_scope_and_mutable_tuple_defaults() -> None:
    sibling = analyze_source_quality(
        """\
def importer():
    import os

def unrelated():
    return os.getcwd()
""",
        categories=["bug"],
    )
    assert "BUG009" in {finding["rule_id"] for finding in sibling["findings"]}

    used = analyze_source_quality(
        """\
def importer():
    import os
    return os.getcwd()
""",
        categories=["bug"],
    )
    assert "BUG009" not in {finding["rule_id"] for finding in used["findings"]}

    mutable = analyze_source_quality(
        "def unsafe(value=([],)):\n    return value\n",
        categories=["bug"],
    )
    assert "BUG001" in {finding["rule_id"] for finding in mutable["findings"]}
    safe = analyze_source_quality(
        "def safe(value=()):\n    return value\n",
        categories=["bug"],
    )
    assert "BUG001" not in {finding["rule_id"] for finding in safe["findings"]}


def test_from_package_submodule_imports_create_module_dependency_cycles() -> None:
    files = [
        _file("pkg/__init__.py", ""),
        _file("pkg/a.py", "from pkg import b\n"),
        _file("pkg/b.py", "from pkg import a\n"),
    ]
    graph, metadata = build_knowledge_graph(REPOSITORY, files)
    module_edges = [
        (graph.nodes[source]["qualified_name"], graph.nodes[target]["qualified_name"])
        for source, target, edge in graph.edges(data=True)
        if edge.get("relationship") == "DEPENDS_ON"
        and graph.nodes[source]["node_type"] == "Module"
        and graph.nodes[target]["node_type"] == "Module"
    ]

    assert ("pkg.a", "pkg.b") in module_edges
    assert ("pkg.b", "pkg.a") in module_edges
    metrics = analyze_graph(graph, metadata["reference_counts"], GraphBuildLimits())
    assert metrics["circular_dependency_groups"] == [["pkg.a", "pkg.b"]]
    assert all(source in graph and target in graph for source, target in graph.edges())


def test_shortest_path_obeys_depth_and_result_limits() -> None:
    graph = nx.MultiDiGraph()
    for index in range(5):
        graph.add_node(str(index), node_type="Module", qualified_name=str(index))
    for index in range(4):
        graph.add_edge(str(index), str(index + 1), relationship="DEPENDS_ON")

    too_deep = execute_query(
        graph,
        {
            "kind": "shortest_path",
            "source_id": "0",
            "target_id": "4",
            "max_depth": 1,
            "max_results": 10,
        },
    )
    assert too_deep == {
        "node_ids": [],
        "found": False,
        "reason": "max_depth",
    }

    too_many_results = execute_query(
        graph,
        {
            "kind": "shortest_path",
            "source_id": "0",
            "target_id": "4",
            "max_depth": 10,
            "max_results": 2,
        },
    )
    assert too_many_results == {
        "node_ids": ["0", "1"],
        "found": True,
        "reason": "max_results",
        "truncated": True,
    }


def test_api_and_graph_metadata_redact_credentials() -> None:
    raw_password = "a secret phrase that must not leak"
    raw_token = "sk-live-123456789012345678901234"
    raw_private_key = (
        "-----BEGIN PRIVATE KEY-----\n"
        "private-content-that-must-not-leak\n"
        "-----END PRIVATE KEY-----"
    )
    source = (
        f'"""API_KEY="{raw_password}" token="{raw_token}"."""\n'
        f"def login(password={raw_password!r}):\n"
        f"    \"\"\"{raw_private_key}\"\"\"\n"
        "    return password\n"
    )

    source_response = TestClient(app).post(
        "/analyze",
        json={"source_code": source},
    )
    assert source_response.status_code == 200
    assert raw_password not in source_response.text
    assert raw_token not in source_response.text
    assert "private-content-that-must-not-leak" not in source_response.text

    graph, _ = build_knowledge_graph(REPOSITORY, [_file("pkg/auth.py", source)])
    serialized = redact_analysis_payload(
        [
            data["metadata"]
            for _, data in graph.nodes(data=True)
            if data["node_type"] == "Function"
        ]
    )
    assert raw_password not in str(serialized)
    assert raw_token not in str(serialized)
    assert "private-content-that-must-not-leak" not in str(serialized)
    graph_parameters = serialized[0]["parameters"]
    assert graph_parameters == [
        {
            "name": "password",
            "kind": "positional_or_keyword",
            "has_default": True,
        }
    ]
    assert serialized[0]["docstring_present"] is True
    assert serialized[0]["parameter_values_omitted"] is True
    assert redact_sensitive_text(f'password="{raw_password}"') == 'password="[REDACTED]"'
    assert "[REDACTED_TOKEN]" in redact_sensitive_text(raw_token)

    api_source = (
        f'def login(password={raw_password!r}):\n'
        f'    """token="{raw_token}"."""\n'
        "    return password\n"
    )
    repository_file = _file("pkg/auth.py", api_source)
    repository_result = {
        "repository": REPOSITORY,
        "analysis": {
            "started_at": "2026-12-16T00:00:00Z",
            "completed_at": "2026-12-16T00:00:00Z",
            "duration_ms": 1,
        },
        "directory_tree": {"name": ".", "type": "directory", "children": {}},
        "metrics": {
            "total_files": 1,
            "analyzed_python_files": 1,
            "configuration_files": 0,
            "total_lines_of_code": 3,
            "functions": 1,
            "methods": 0,
            "classes": 0,
            "imports": 0,
            "function_calls": 0,
            "source_files": 1,
            "test_files": 0,
            "successful_files": 1,
            "skipped_files": 0,
            "failed_files": 0,
        },
        "largest_python_files": [],
        "files": [repository_file],
        "skipped": [],
    }
    from backend.app.api import routes

    original_analyze_repository = routes.analyze_repository
    try:
        routes.analyze_repository = lambda *args, **kwargs: repository_result
        response = TestClient(app).post(
            "/analyze/repository",
            json={"repository_url": "https://github.com/audit/fixture"},
        )
    finally:
        routes.analyze_repository = original_analyze_repository
    assert response.status_code == 200
    assert raw_password not in response.text
    assert raw_token not in response.text


def test_symlinked_directories_are_reported_without_traversal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    link_directory = tmp_path / "linked"
    link_directory.mkdir()
    (link_directory / "hidden.py").write_text("value = 1\n", encoding="utf-8")
    original_is_symlink = Path.is_symlink

    def mark_link(path: Path) -> bool:
        return path == link_directory or original_is_symlink(path)

    monkeypatch.setattr(Path, "is_symlink", mark_link)
    result = discover_files(tmp_path)

    assert {"path": "linked", "reason": "symlink"} in result.skipped
    assert "linked/hidden.py" not in {item.path for item in result.files}


def test_repository_total_analysis_timeout_raises_timeout_error() -> None:
    def git_runner(url, owner, name, reference, destination, timeout_seconds):
        destination.mkdir(parents=True)
        return RepositoryInfo(owner, name, url, reference, "main", None, "a" * 40)

    def discovery_runner(repository_path: Path, **kwargs):
        file_path = repository_path / "sample.py"
        file_path.write_text("value = 1\n", encoding="utf-8")
        file_item = DiscoveredFile(
            path="sample.py",
            absolute_path=file_path,
            kind="python",
            size=file_path.stat().st_size,
            sha256="b" * 64,
        )
        return DiscoveryResult(
            files=[file_item],
            skipped=[],
            directory_tree={"name": ".", "type": "directory", "children": {}},
            total_size=file_item.size,
        )

    def slow_quality(*args):
        time.sleep(1.05)
        return {}

    with pytest.raises(RepositoryTimeoutError):
        analyze_repository(
            "https://github.com/audit/fixture.git",
            "audit",
            "fixture",
            None,
            analysis_timeout=1,
            git_runner=git_runner,
            discovery_runner=discovery_runner,
            file_analysis_callback=slow_quality,
        )


def test_repository_timeout_does_not_drain_all_queued_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def git_runner(url, owner, name, reference, destination, timeout_seconds):
        destination.mkdir(parents=True)
        return RepositoryInfo(owner, name, url, reference, "main", None, "a" * 40)

    def discovery_runner(repository_path: Path, **kwargs):
        files = []
        for index in range(24):
            relative_path = f"sample_{index}.py"
            file_path = repository_path / relative_path
            file_path.write_text("value = 1\n", encoding="utf-8")
            files.append(
                DiscoveredFile(
                    path=relative_path,
                    absolute_path=file_path,
                    kind="python",
                    size=file_path.stat().st_size,
                    sha256="b" * 64,
                )
            )
        return DiscoveryResult(
            files=files,
            skipped=[],
            directory_tree={"name": ".", "type": "directory", "children": {}},
            total_size=sum(item.size for item in files),
        )

    def slow_analyze_source(source: str, file_path: str) -> dict[str, Any]:
        time.sleep(0.2)
        return {
            "imports": [],
            "functions": [],
            "classes": [],
            "statistics": {},
        }

    monkeypatch.setattr(
        repository_analysis_module,
        "analyze_source",
        slow_analyze_source,
    )
    started = time.monotonic()
    with pytest.raises(RepositoryTimeoutError):
        analyze_repository(
            "https://github.com/audit/fixture.git",
            "audit",
            "fixture",
            None,
            analysis_timeout=1,
            max_workers=2,
            git_runner=git_runner,
            discovery_runner=discovery_runner,
        )

    assert time.monotonic() - started < 2


def test_all_six_application_api_endpoints_respond_with_fake_ingestion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty_metrics = {
        "total_files": 0,
        "analyzed_python_files": 0,
        "configuration_files": 0,
        "total_lines_of_code": 0,
        "functions": 0,
        "methods": 0,
        "classes": 0,
        "imports": 0,
        "function_calls": 0,
        "source_files": 0,
        "test_files": 0,
        "successful_files": 0,
        "skipped_files": 0,
        "failed_files": 0,
    }
    repository_result = {
        "repository": REPOSITORY,
        "analysis": {
            "started_at": "2026-12-16T00:00:00Z",
            "completed_at": "2026-12-16T00:00:00Z",
            "duration_ms": 0,
        },
        "directory_tree": {"name": ".", "type": "directory", "children": {}},
        "metrics": empty_metrics,
        "largest_python_files": [],
        "files": [],
        "skipped": [],
    }
    monkeypatch.setattr(
        route_module,
        "analyze_repository",
        lambda *args, **kwargs: repository_result,
    )
    client = TestClient(app)
    base = {"repository_url": "https://github.com/audit/fixture"}

    responses = [
        client.get("/health"),
        client.post("/analyze", json={"source_code": "value = 1"}),
        client.post("/analyze/repository", json=base),
        client.post("/analyze/graph", json=base),
        client.post("/analyze/quality/source", json={"source_code": "value = 1"}),
        client.post("/analyze/quality", json=base),
    ]
    assert [response.status_code for response in responses] == [200] * 6

def test_neighborhood_exact_limit_and_colliding_module_ownership() -> None:
    graph, meta = build_knowledge_graph(
        REPOSITORY, [_file("m.py", "")], GraphBuildLimits(max_edges=2)
    )
    assert meta["truncation_reasons"] == []
    module = next(n for n, d in graph.nodes(data=True) if d["node_type"] == "Module")
    result = execute_query(graph, dict(kind="neighborhood", source_id=module, max_depth=1, max_results=3))
    assert set(result["node_ids"]) == set(graph)
    files = [
        _file("pkg.py", "def f(): return print(1)\n"),
        _file("pkg/__init__.py", "def f(): return print(2)\n"),
    ]
    graph, meta = build_knowledge_graph(REPOSITORY, files)
    defines = [(a, b) for a, b, d in graph.edges(data=True) if d["relationship"] == "DEFINES"]
    assert len(defines) == 2
    assert all(graph.nodes[a]["path"] == graph.nodes[b]["path"] for a, b in defines)
    calls = [a for a, _, d in graph.edges(data=True) if d["relationship"] == "CALLS"]
    assert {graph.nodes[a]["path"] for a in calls} == {"pkg.py", "pkg/__init__.py"}
    limited, meta = build_knowledge_graph(
        REPOSITORY, [_file("a.py", ""), _file("b.py", "print(1)")], GraphBuildLimits(max_nodes=3)
    )
    assert not any(d["relationship"] == "CALLS" for _, _, d in limited.edges(data=True))


def test_discovery_bounds_ignore_rules_and_checks_test_bytes(tmp_path, monkeypatch):
    from backend.app.repository import RepositoryResourceError

    (tmp_path / ".git").mkdir()
    (tmp_path / ".git/hidden.py").write_bytes(b"pass")
    ignore = tmp_path / ".gitignore"
    ignore.write_bytes(b"!.git/\n")
    (tmp_path / "test_bad.py").write_bytes(b"\0")
    (tmp_path / "test_encoding.py").write_bytes(b"\xff")
    (tmp_path / "tests.py").write_bytes(b"pass")
    result = discover_files(tmp_path)
    assert [(f.path, f.kind) for f in result.files] == [("tests.py", "test")]
    reasons = {s["path"]: s["reason"] for s in result.skipped}
    assert reasons["test_bad.py"] == "binary"
    assert reasons["test_encoding.py"] == "unsupported_encoding"
    ignore.write_bytes(b"x" * 262145)
    with pytest.raises(RepositoryResourceError):
        discover_files(tmp_path)
    monkeypatch.setattr(Path, "is_symlink", lambda p: p == ignore)
    assert {"path": ".gitignore", "reason": "symlink"} in discover_files(tmp_path).skipped
    with pytest.raises(RepositoryTimeoutError):
        discover_files(tmp_path, deadline=0)


@pytest.mark.parametrize("endpoint", ["repository", "graph", "quality"])
def test_shared_repository_validation_never_starts_ingestion(endpoint, monkeypatch):
    monkeypatch.setattr(route_module, "analyze_repository", lambda *a, **kw: pytest.fail("unexpected clone"))
    client = TestClient(app)
    for invalid in (
        {"commit": "not-a-sha"}, {"ignore_patterns": ["[z-a]"]},
        {"branch": "bad/.ref"}, {"repository_url": "https://github.com/x/.."},
        {"sentinel-extra-field": "sensitive-input"},
    ):
        response = client.post(
            "/analyze/" + endpoint, json={"repository_url": REPOSITORY["url"], **invalid}
        )
        assert response.status_code == 422
        assert "sensitive-input" not in response.text
        assert "sentinel-extra-field" not in response.text


def test_quality_and_directory_redaction_and_unicode(monkeypatch, caplog):
    token = "ghp_" + "X" * 30
    client = TestClient(app)
    response = client.post("/analyze/quality/source", json={
        "filename": token + ".py", "source_code": "def f(items=[]): return items",
    })
    assert response.status_code == 200
    assert token not in response.text
    assert token not in str(redact_analysis_payload({"children": {token: {"name": token}}}))
    assert "sentinel" not in redact_sensitive_text('{"db_password": "sentinel"}')
    assert client.post("/analyze", json={"source_code": r"def f(): '\ud800'"}).status_code == 200
    from backend.app.quality import engine

    def fail(*args):
        raise RuntimeError(token)

    monkeypatch.setattr(engine, "analyze_bugs", fail)
    partial = client.post("/analyze/quality/source", json={
        "source_code": "pass", "filename": token + ".py", "categories": ["bug"],
    })
    assert partial.json()["analysis_coverage"]["status"] == "partial"
    assert "quality_analyzer_failed" in caplog.text
    assert token not in partial.text + caplog.text


def test_quality_deadline_is_not_a_successful_partial_report(monkeypatch):
    from backend.app.quality import engine
    from backend.app.quality.errors import QualityAnalysisTimeoutError

    def timeout(*args):
        raise QualityAnalysisTimeoutError()

    monkeypatch.setattr(engine, "analyze_security", timeout)
    response = TestClient(app).post("/analyze/quality/source", json={"source_code": "pass"})
    assert response.status_code == 504
    assert response.json()["detail"]["code"] == "quality_analysis_timeout"


def test_scoped_handles_numeric_identity_and_annotations():
    result = analyze_source_quality(
        "from typing import List\n"
        "def a(x: List[int]):\n    handle = open('a')\n"
        "def b():\n    handle = open('b')\n    handle.close()\n"
        "x is 1\nx is 0\nx is False\nx is ...\n", categories=["bug"]
    )
    assert {(f["rule_id"], f["start_line"]) for f in result["findings"]} == {
        ("BUG008", 3), ("BUG007", 7), ("BUG007", 8),
    }


def test_security_positive_and_negative_controls():
    result = analyze_source_quality(
        "from yaml import SafeLoader as Safe\nimport yaml\n"
        "yaml.load(data, Safe)\nyaml.load(data, Loader=other.SafeLoader)\n"
        "check(verify=False)\nrequests.get(url, verify=False)\n"
        "cursor.execute('SELECT ' + '1')\n"
        "def f(api_key='synthetic-12345'): pass\n",
        categories=["security"],
    )
    assert {(f["rule_id"], f["start_line"]) for f in result["findings"]} == {
        ("SEC110", 4), ("SEC108", 6), ("SEC101", 8),
    }
    assert "synthetic-12345" not in str(result)


def test_match_boolean_runs_and_parameter_order():
    result = analyze_source_quality(
        "def f(x, y):\n    match x:\n        case 1: return x and y.attr and True\n"
        "        case _: return False\n"
        "def a(x, y): return x - y\n"
        "def b(x, y): return y - x\n"
        "def c(m, n): return m - n\n",
        thresholds=QualityThresholds(min_duplicate_lines=1),
    )
    function = result["file_metrics"]["functions"][0]
    assert (function["cyclomatic_complexity"], function["cognitive_complexity"]) == (4, 3)
    assert len(result["duplicate_groups"]) == 1
    assert [m["qualified_name"] for m in result["duplicate_groups"][0]["members"]] == ["a", "c"]


def test_repository_from_imports_and_redefinitions():
    def fixture(url, owner, name, reference, destination, timeout_seconds):
        (destination / "pkg").mkdir(parents=True)
        (destination / "pkg/a.py").write_bytes(
            b"from .b import ok\nfrom os import path\ndef f(): pass\ndef f(): pass\n"
        )
        (destination / "pkg/b.py").write_bytes(b"def ok(): pass\n")
        return RepositoryInfo(owner, name, url, reference, "main", None, "a" * 40)

    result = analyze_repository(REPOSITORY["url"], "audit", "fixture", None, git_runner=fixture)
    file = result["files"][0]
    assert file["candidate_internal_imports"] == ["pkg.b"]
    assert file["candidate_external_imports"] == ["os"]
    assert len({item["id"] for item in file["functions"]}) == 2


def test_local_imports_class_scope_and_package_self_cycle():
    files = [
        _file("pkg/__init__.py", "from . import child"),
        _file("pkg/child.py", "def f(): pass\nclass A:\n def f(self): pass\n def g(self): f()\n"
              "def foo():\n import math as m\n return m.sqrt(1)\n"
              "def bar(): return m.sqrt(1)\n"),
    ]
    graph, meta = build_knowledge_graph(REPOSITORY, files)
    assert not any(a == b and d["relationship"] == "DEPENDS_ON" for a, b, d in graph.edges(data=True))
    calls = {
        (graph.nodes[a]["qualified_name"], graph.nodes[b]["qualified_name"])
        for a, b, d in graph.edges(data=True) if d["relationship"] == "CALLS"
    }
    assert calls == {("pkg.child.A.g", "pkg.child.f"), ("pkg.child.foo", "math")}
    assert meta["reference_counts"]["unresolved"] == 1


def test_scoped_security_aliases_and_dynamic_call_evidence():
    source = "def a():\n import pickle as p\n p.loads(data)\ndef b(): p.loads(data)\n"
    result = analyze_source_quality(source, categories=["security"])
    assert [f["start_line"] for f in result["findings"]] == [3]
    source = "def a(x=factory('sentinel').read()): pass"
    calls = analyze_source(source)["calls"]
    assert "sentinel" not in str(calls)
    assert all(c["enclosing_scope"] is None for c in calls)
    assert "sentinel" not in redact_sensitive_text("token=Bearer sentinel")


def test_git_arguments_environment_and_shared_deadline(tmp_path, monkeypatch):
    import subprocess
    from types import SimpleNamespace
    from backend.app import repository

    calls = []
    ticks = iter([0, 0, 1, 2])
    monkeypatch.setattr(repository, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_ASKPASS", "unused")

    def capture(command, **options):
        calls.append((command, options))
        return subprocess.CompletedProcess(command, 0, "a" * 40, "")

    monkeypatch.setattr(repository.subprocess, "run", capture)
    destination = tmp_path / "checkout"
    with pytest.raises(repository.RepositoryValidationError):
        repository.clone_repository("https://example.invalid/x/y", "x", "y", None, destination)
    with pytest.raises(repository.RepositoryValidationError):
        repository.clone_repository(REPOSITORY["url"], "audit", "fixture", "--option", destination)
    assert not calls
    with pytest.raises(RepositoryTimeoutError):
        repository.clone_repository(REPOSITORY["url"], "audit", "fixture", "main", destination, 2)
    assert [kwargs["timeout"] for _, kwargs in calls] == [2, 1]
    command, options = calls[0]
    assert not options.get("shell")
    assert command[-3:] == ["--", REPOSITORY["url"], str(destination)]
    assert "http.followRedirects=false" in command
    assert "credential.helper=" in command
    assert options["env"]["GIT_ALLOW_PROTOCOL"] == "https"
    assert "GIT_CONFIG_COUNT" not in options["env"]
    assert "GIT_ASKPASS" not in options["env"]


def test_graph_query_validation_and_repository_error_codes(monkeypatch):
    from backend.app.repository import RepositoryResourceError, RepositoryError

    client = TestClient(app)
    base = {"repository_url": REPOSITORY["url"]}
    invalid = client.post("/analyze/graph", json={
        **base, "query": {"kind": "shortest_path", "source_id": "x"},
    })
    assert invalid.status_code == 422
    for error, expected, code in (
        (RepositoryResourceError, 413, "repository_resource_limit"),
        (RepositoryTimeoutError, 504, "repository_timeout"),
        (RepositoryError, 502, "repository_ingestion_error"),
    ):
        def fail(*args, **kwargs):
            raise error("internal-sentinel")

        monkeypatch.setattr(route_module, "analyze_repository", fail)
        for endpoint in ("repository", "graph", "quality"):
            response = client.post("/analyze/" + endpoint, json=base)
            assert response.status_code == expected
            assert response.json()["detail"]["code"] == code
            assert "internal-sentinel" not in response.text


def test_bom_comment_line_counts_and_mi_boundary():
    stats = analyze_source("\ufeff# comment\r\n\r\nx = 1\r\n")["statistics"]
    assert [stats[k] for k in ("total_lines", "comment_lines", "blank_lines", "code_lines")] == [3, 1, 1, 1]
    assert analyze_source_quality("pass")["file_metrics"]["maintainability_index"] == 100.0
