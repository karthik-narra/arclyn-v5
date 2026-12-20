from __future__ import annotations

from typing import Any

import networkx as nx
import pytest
from fastapi.testclient import TestClient

from backend.app.analyzer.parser import analyze_source
from backend.app.api import routes
from backend.app.graph.algorithms import analyze_graph
from backend.app.graph.builder import GraphBuildLimits, _GraphBuilder, build_knowledge_graph
from backend.app.graph.errors import GraphAnalysisTimeoutError
from backend.app.graph.queries import execute_query, lookup_node
from backend.app.main import app


REPOSITORY = {
    "owner": "example",
    "name": "sample",
    "url": "https://github.com/example/sample",
    "commit_sha": "a" * 40,
}


def _file(path: str, source: str) -> dict[str, Any]:
    result = analyze_source(source, path)
    result.update(
        {
            "path": path,
            "module": path[:-3].replace("/", ".").replace(".__init__", ""),
            "kind": "python",
            "hash": "b" * 64,
            "size": len(source),
            "status": "success",
        }
    )
    return result


def _known_repository() -> list[dict[str, Any]]:
    return [
        _file(
            "pkg/a.py",
            """
from .b import work as run_work
import requests
from ...outside import unreachable

class Parent:
    pass

class Child(Parent):
    def call(self):
        self.helper()
        return run_work()

    def helper(self):
        return 1

class Outer:
    class Inner:
        pass

def outer():
    def nested():
        return run_work()
    return nested()

def duplicate():
    return 1

def duplicate():
    return 2

def ambiguous_use():
    return duplicate()

def external_use():
    return requests.get("https://example.invalid")

def missing_use():
    return not_defined()
""",
        ),
        _file(
            "pkg/b.py",
            """
from pkg.a import Child as ImportedChild
from .a import Parent

def work():
    return 1

def duplicate():
    return 3

def use_duplicate():
    return duplicate()

def use_imported_class():
    return ImportedChild()
""",
        ),
    ]


def test_graph_builds_nodes_cross_file_calls_imports_inheritance_and_cycles() -> None:
    graph, metadata = build_knowledge_graph(REPOSITORY, _known_repository())

    nodes = list(graph.nodes(data=True))
    edges = list(graph.edges(data=True))
    assert {data["node_type"] for _, data in nodes} >= {
        "Repository",
        "Package",
        "Module",
        "File",
        "Class",
        "Function",
        "Method",
        "External dependency",
        "Unresolved symbol",
    }

    work_id = next(
        node_id for node_id, data in nodes
        if data["node_type"] == "Function" and data["qualified_name"] == "pkg.b.work"
    )
    call_id = next(
        node_id for node_id, data in nodes
        if data["node_type"] == "Method" and data["qualified_name"] == "pkg.a.Child.call"
    )
    assert any(
        source == call_id and target == work_id and data["relationship"] == "CALLS"
        for source, target, data in edges
    )
    helper_id = next(
        node_id for node_id, data in nodes
        if data["node_type"] == "Method" and data["qualified_name"] == "pkg.a.Child.helper"
    )
    assert any(
        source == call_id and target == helper_id and data["relationship"] == "CALLS"
        for source, target, data in edges
    )
    outer_id = next(
        node_id for node_id, data in nodes
        if data["node_type"] == "Function" and data["qualified_name"] == "pkg.a.outer"
    )
    nested_id = next(
        node_id for node_id, data in nodes
        if data["node_type"] == "Function" and data["qualified_name"] == "pkg.a.outer.nested"
    )
    assert any(
        source == outer_id and target == nested_id and data["relationship"] == "DEFINES"
        for source, target, data in edges
    )
    outer_class_id = next(
        node_id for node_id, data in nodes
        if data["node_type"] == "Class" and data["qualified_name"] == "pkg.a.Outer"
    )
    inner_class_id = next(
        node_id for node_id, data in nodes
        if data["node_type"] == "Class" and data["qualified_name"] == "pkg.a.Outer.Inner"
    )
    assert any(
        source == outer_class_id and target == inner_class_id and data["relationship"] == "DEFINES"
        for source, target, data in edges
    )
    b_duplicate_id = next(
        node_id for node_id, data in nodes
        if data["node_type"] == "Function" and data["qualified_name"] == "pkg.b.duplicate"
    )
    b_use_id = next(
        node_id for node_id, data in nodes
        if data["node_type"] == "Function" and data["qualified_name"] == "pkg.b.use_duplicate"
    )
    assert any(
        source == b_use_id and target == b_duplicate_id and data["relationship"] == "CALLS"
        for source, target, data in edges
    )

    child_id = next(
        node_id for node_id, data in nodes
        if data["node_type"] == "Class" and data["qualified_name"] == "pkg.a.Child"
    )
    parent_id = next(
        node_id for node_id, data in nodes
        if data["node_type"] == "Class" and data["qualified_name"] == "pkg.a.Parent"
    )
    assert any(
        source == child_id and target == parent_id and data["relationship"] == "INHERITS"
        for source, target, data in edges
    )
    metrics = analyze_graph(graph, metadata["reference_counts"], GraphBuildLimits())
    assert metrics["circular_dependency_groups"] == [["pkg.a", "pkg.b"]]
    assert metrics["internal_dependency_edges"] >= 2
    assert metrics["external_dependency_edges"] >= 1
    assert metadata["reference_counts"]["ambiguous"] >= 1
    assert metadata["reference_counts"]["unresolved"] >= 1
    assert metadata["reference_counts"]["external"] >= 1
    assert any(
        node_data["node_type"] == "External dependency"
        and node_data["qualified_name"] == "requests"
        for _, node_data in nodes
    )


def test_absolute_relative_aliases_and_duplicate_names_are_not_guessed() -> None:
    graph, metadata = build_knowledge_graph(REPOSITORY, _known_repository())
    relationships = [
        data
        for _, _, data in graph.edges(data=True)
        if data["relationship"] == "REFERENCES"
    ]
    assert any(
        edge.get("evidence") == "from pkg.a import Child"
        and edge.get("resolution_status") == "resolved"
        for edge in relationships
    )
    assert any(
        diagnostic["name"] == "duplicate"
        and diagnostic["resolution_status"] == "ambiguous"
        for diagnostic in metadata["resolution_diagnostics"]
    )
    assert any(
        diagnostic["name"] == "not_defined"
        and diagnostic["resolution_status"] == "unresolved"
        for diagnostic in metadata["resolution_diagnostics"]
    )
    assert any(
        "escapes package" in diagnostic["evidence"]
        and diagnostic["resolution_status"] == "unresolved"
        for diagnostic in metadata["resolution_diagnostics"]
    )


def test_graph_algorithms_queries_empty_disconnected_and_limits() -> None:
    files = [
        _file("one.py", "def one():\n    return 1\n"),
        _file("two.py", "def two():\n    return 2\n"),
    ]
    graph, metadata = build_knowledge_graph(REPOSITORY, files)
    modules = {
        data["qualified_name"]: node_id
        for node_id, data in graph.nodes(data=True)
        if data["node_type"] == "Module"
    }
    one_id = modules["one"]
    two_id = modules["two"]
    graph.add_edge(one_id, two_id, relationship="DEPENDS_ON")
    graph.add_edge(two_id, one_id, relationship="DEPENDS_ON")

    bfs = execute_query(
        graph,
        {"kind": "bfs", "source_id": one_id, "max_depth": 2, "max_results": 10},
    )
    dfs = execute_query(
        graph,
        {"kind": "dfs", "source_id": one_id, "max_depth": 2, "max_results": 10},
    )
    path = execute_query(
        graph,
        {
            "kind": "shortest_path",
            "source_id": one_id,
            "target_id": two_id,
            "max_depth": 2,
            "max_results": 10,
        },
    )
    assert bfs["node_ids"][0] == one_id
    assert dfs["node_ids"][0] == one_id
    assert path == {"node_ids": [one_id, two_id], "found": True, "reason": None}
    outgoing = execute_query(
        graph,
        {"kind": "outgoing_dependencies", "source_id": one_id, "max_depth": 1, "max_results": 10},
    )
    incoming = execute_query(
        graph,
        {"kind": "incoming_dependencies", "source_id": one_id, "max_depth": 1, "max_results": 10},
    )
    bounded = execute_query(
        graph,
        {"kind": "bfs", "source_id": one_id, "max_depth": 0, "max_results": 1},
    )
    assert two_id in outgoing["node_ids"]
    assert two_id in incoming["node_ids"]
    assert bounded["node_ids"] == [one_id]
    assert lookup_node(graph, one_id)["node_type"] == "Module"
    assert lookup_node(graph, "missing") is None

    metrics = analyze_graph(graph, metadata["reference_counts"], GraphBuildLimits())
    assert metrics["circular_dependency_groups"] == [["one", "two"]]
    assert metrics["centrality_rankings"]["degree"]
    assert metrics["degree_rankings"]["in_degree"]
    assert metrics["degree_rankings"]["out_degree"]

    limited, limited_metadata = build_knowledge_graph(
        REPOSITORY, files, GraphBuildLimits(max_nodes=2, max_edges=1)
    )
    assert limited.number_of_nodes() <= 2
    assert limited.number_of_edges() <= 1
    assert limited_metadata["truncation_reasons"]
    assert all(
        source in limited and target in limited
        for source, target in limited.edges()
    )

    diagnostics_limited, diagnostics_metadata = build_knowledge_graph(
        REPOSITORY,
        _known_repository(),
        GraphBuildLimits(max_diagnostics=1),
    )
    assert diagnostics_limited.number_of_nodes() > 1
    assert diagnostics_metadata["diagnostics_truncated"] is True
    assert diagnostics_metadata["truncation_reasons"] == []

    empty, empty_metadata = build_knowledge_graph(REPOSITORY, [])
    empty_metrics = analyze_graph(empty, empty_metadata["reference_counts"], GraphBuildLimits())
    assert empty.number_of_nodes() == 1
    assert empty_metrics["graph_density"] == 0
    assert empty_metrics["component_statistics"]["isolated_nodes"] == 1
    disconnected = nx.DiGraph()
    disconnected.add_node("left", node_type="Module", qualified_name="left")
    disconnected.add_node("right", node_type="Module", qualified_name="right")
    disconnected_metrics = analyze_graph(
        disconnected,
        {},
        GraphBuildLimits(),
    )
    assert disconnected_metrics["component_statistics"]["weakly_connected_components"] == 2
    assert disconnected_metrics["component_statistics"]["isolated_nodes"] == 2


def test_builder_edge_limit_uses_constant_time_count(monkeypatch) -> None:
    builder = _GraphBuilder(REPOSITORY, [], GraphBuildLimits(max_edges=1))
    builder.add_node("source", "source", "Module")
    builder.add_node("target", "target", "Module")

    def edge_count_must_not_scan_graph():
        pytest.fail("GraphBuilder must not call NetworkX number_of_edges for each insertion")

    monkeypatch.setattr(builder.graph, "number_of_edges", edge_count_must_not_scan_graph)
    assert builder.add_edge("source", "target", "DEPENDS_ON") is True
    assert builder.edge_count == 1
    assert builder.add_edge("source", "target", "IMPORTS") is False
    assert builder.edge_count == 1


def test_node_limit_does_not_index_or_resolve_rejected_class_nodes() -> None:
    file_result = _file(
        "sample.py",
        "class Child(Parent):\n    pass\n\nclass Parent:\n    pass\n\ndef factory():\n    return Parent()\n",
    )
    builder = _GraphBuilder(REPOSITORY, [file_result], GraphBuildLimits(max_nodes=4))
    graph, metadata = builder.build()

    assert graph.number_of_nodes() == 4
    assert "max_graph_nodes" in metadata["truncation_reasons"]
    assert "sample.Parent" not in builder.symbols
    assert "sample.Parent" in builder.omitted_symbols
    assert all(
        node_id in graph
        for index in (builder.modules, builder.packages, builder.symbols)
        for node_ids in index.values()
        for node_id in node_ids
    )
    assert all(source in graph and target in graph for source, target in graph.edges())
    assert all(
        candidate_id in graph
        for diagnostic in metadata["resolution_diagnostics"]
        for candidate_id in diagnostic["candidate_node_ids"]
    )
    inheritance = [
        diagnostic
        for diagnostic in metadata["resolution_diagnostics"]
        if diagnostic["reference_kind"] == "inheritance"
    ]
    assert len(inheritance) == 1
    assert inheritance[0]["name"] == "Parent"
    assert inheritance[0]["resolution_status"] == "unresolved"
    assert inheritance[0]["candidate_node_ids"] == []
    calls = [
        diagnostic
        for diagnostic in metadata["resolution_diagnostics"]
        if diagnostic["reference_kind"] == "call" and diagnostic["name"] == "Parent"
    ]
    assert len(calls) == 1
    assert calls[0]["resolution_status"] == "unresolved"
    assert calls[0]["candidate_node_ids"] == []

    duplicate_file = _file(
        "sample.py",
        "class Child(Parent):\n    pass\n\nclass Parent:\n    pass\n\nclass Parent:\n    pass\n",
    )
    duplicate_builder = _GraphBuilder(
        REPOSITORY,
        [duplicate_file],
        GraphBuildLimits(max_nodes=5),
    )
    duplicate_graph, duplicate_metadata = duplicate_builder.build()
    duplicate_inheritance = next(
        diagnostic
        for diagnostic in duplicate_metadata["resolution_diagnostics"]
        if diagnostic["reference_kind"] == "inheritance"
    )
    assert duplicate_inheritance["resolution_status"] == "ambiguous"
    assert len(duplicate_inheritance["candidate_node_ids"]) == 1
    assert all(
        candidate_id in duplicate_graph
        for candidate_id in duplicate_inheritance["candidate_node_ids"]
    )
    assert not any(
        data["relationship"] == "INHERITS"
        for _, _, data in duplicate_graph.edges(data=True)
    )


def test_graph_build_and_algorithm_deadlines_raise_structured_timeout() -> None:
    with pytest.raises(GraphAnalysisTimeoutError):
        build_knowledge_graph(
            REPOSITORY,
            [],
            GraphBuildLimits(timeout_seconds=0),
        )

    graph = nx.MultiDiGraph()
    graph.add_node("module", node_type="Module", qualified_name="module")
    with pytest.raises(GraphAnalysisTimeoutError):
        analyze_graph(
            graph,
            {},
            GraphBuildLimits(timeout_seconds=0),
        )


def test_centrality_scores_have_expected_values() -> None:
    graph = nx.MultiDiGraph()
    graph.add_node("a", node_type="Module", qualified_name="a")
    graph.add_node("b", node_type="Module", qualified_name="b")
    graph.add_edge("a", "b", relationship="DEPENDS_ON")

    metrics = analyze_graph(graph, {}, GraphBuildLimits())

    assert metrics["centrality_rankings"]["degree"][0]["score"] == 1.0
    page_rank = {
        item["node_id"]: item["score"]
        for item in metrics["centrality_rankings"]["page_rank"]
    }
    assert page_rank == pytest.approx({"a": 0.35087736, "b": 0.64912264})
    assert all(
        item["score"] == 0.0
        for item in metrics["centrality_rankings"]["betweenness"]
    )
    assert metrics["degree_rankings"]["out_degree"][0]["node_id"] == "a"
    assert metrics["degree_rankings"]["in_degree"][0]["node_id"] == "b"


def test_graph_output_is_deterministic() -> None:
    first, first_meta = build_knowledge_graph(REPOSITORY, _known_repository())
    second, second_meta = build_knowledge_graph(REPOSITORY, list(reversed(_known_repository())))
    first_nodes = sorted((node_id, data) for node_id, data in first.nodes(data=True))
    second_nodes = sorted((node_id, data) for node_id, data in second.nodes(data=True))
    first_edges = sorted((source, target, data["id"]) for source, target, data in first.edges(data=True))
    second_edges = sorted((source, target, data["id"]) for source, target, data in second.edges(data=True))
    assert first_nodes == second_nodes
    assert first_edges == second_edges
    assert first_meta["reference_counts"] == second_meta["reference_counts"]


def test_graph_api_validation_and_single_analysis(monkeypatch) -> None:
    client = TestClient(app)
    invalid = client.post(
        "/analyze/graph",
        json={"repository_url": "http://github.com/example/sample"},
    )
    too_many_nodes = client.post(
        "/analyze/graph",
        json={
            "repository_url": "https://github.com/example/sample",
            "max_graph_nodes": 50001,
        },
    )
    invalid_graph_timeout = client.post(
        "/analyze/graph",
        json={
            "repository_url": "https://github.com/example/sample",
            "graph_timeout_seconds": 601,
        },
    )
    assert invalid.status_code == 422
    assert too_many_nodes.status_code == 422
    assert invalid_graph_timeout.status_code == 422

    calls = []

    def fake_analyze_repository(url, owner, name, reference, **kwargs):
        calls.append(url)
        return {"repository": REPOSITORY, "files": _known_repository()}

    monkeypatch.setattr(routes, "analyze_repository", fake_analyze_repository)
    response = client.post(
        "/analyze/graph",
        json={
            "repository_url": "https://github.com/example/sample",
            "max_graph_nodes": 100,
            "max_graph_edges": 200,
            "query": {
                "kind": "bfs",
                "source_id": "not-present",
                "max_depth": 2,
                "max_results": 10,
            },
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["graph"]["multigraph"] is True
    assert payload["metrics"]["total_nodes"] == len(payload["graph"]["nodes"])
    assert payload["query_result"]["reason"] == "source_not_found"
    assert calls == ["https://github.com/example/sample.git"]

    monkeypatch.setattr(
        routes,
        "build_knowledge_graph",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            GraphAnalysisTimeoutError("timeout")
        ),
    )
    timed_out = client.post(
        "/analyze/graph",
        json={"repository_url": "https://github.com/example/sample"},
    )
    assert timed_out.status_code == 504
    assert timed_out.json()["detail"]["code"] == "graph_analysis_timeout"
