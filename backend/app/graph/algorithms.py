"""Bounded graph algorithms and explicitly defined repository metrics."""

from __future__ import annotations

import logging
import math
import time
from collections import Counter
from typing import Any

import networkx as nx

from .builder import Graph, GraphBuildLimits
from .errors import GraphAnalysisTimeoutError

logger = logging.getLogger(__name__)


def _simple_projection(graph: Graph) -> nx.DiGraph:
    projection = nx.DiGraph()
    projection.add_nodes_from(graph.nodes(data=True))
    projection.add_edges_from((source, target) for source, target in graph.edges())
    return projection


def _page_rank(
    graph: nx.DiGraph,
    alpha: float = 0.85,
    max_iterations: int = 100,
    tolerance: float = 1e-6,
) -> dict[str, float]:
    """Calculate uniform-personalization PageRank without optional NumPy/SciPy."""
    nodes = sorted(graph)
    if not nodes:
        return {}

    node_count = len(nodes)
    initial_score = 1.0 / node_count
    scores = {node: initial_score for node in nodes}
    successors = {node: sorted(graph.successors(node)) for node in nodes}
    dangling_nodes = [node for node in nodes if not successors[node]]
    base_score = (1.0 - alpha) / node_count

    for _ in range(max_iterations):
        dangling_score = alpha * math.fsum(scores[node] for node in dangling_nodes) / node_count
        updated = {node: base_score + dangling_score for node in nodes}
        for source in nodes:
            targets = successors[source]
            if not targets:
                continue
            contribution = alpha * scores[source] / len(targets)
            for target in targets:
                updated[target] += contribution

        difference = math.fsum(abs(updated[node] - scores[node]) for node in nodes)
        scores = updated
        if difference < tolerance * node_count:
            return scores

    raise nx.PowerIterationFailedConvergence(max_iterations)


def analyze_graph(
    graph: Graph,
    reference_counts: dict[str, int],
    limits: GraphBuildLimits,
) -> dict[str, Any]:
    """Calculate graph statistics; cycle analysis is restricted to module dependencies."""
    started = time.perf_counter()

    def check_deadline() -> None:
        if time.perf_counter() - started >= limits.timeout_seconds:
            raise GraphAnalysisTimeoutError("Graph algorithms exceeded their time limit")

    node_counts = Counter(data["node_type"] for _, data in graph.nodes(data=True))
    edge_counts = Counter(data["relationship"] for _, _, data in graph.edges(data=True))
    projection = _simple_projection(graph)
    node_count = graph.number_of_nodes()
    edge_count = graph.number_of_edges()
    check_deadline()

    dependency_edges = [
        (source, target, data)
        for source, target, data in graph.edges(data=True)
        if data.get("relationship") == "DEPENDS_ON"
    ]
    internal_dependencies = sum(
        graph.nodes[source].get("node_type") == "Module"
        and graph.nodes[target].get("node_type") == "Module"
        for source, target, _ in dependency_edges
    )
    external_dependencies = sum(
        graph.nodes[target].get("node_type") == "External dependency"
        for _, target, _ in dependency_edges
    )

    module_dependency_graph = nx.DiGraph()
    module_ids = [
        node_id
        for node_id, data in graph.nodes(data=True)
        if data.get("node_type") == "Module"
    ]
    module_dependency_graph.add_nodes_from(module_ids)
    module_dependency_graph.add_edges_from(
        (source, target)
        for source, target, data in dependency_edges
        if source in module_dependency_graph and target in module_dependency_graph
    )
    cycles = []
    for component in nx.strongly_connected_components(module_dependency_graph):
        check_deadline()
        if len(component) > 1 or any(module_dependency_graph.has_edge(node, node) for node in component):
            cycles.append(
                sorted(
                    graph.nodes[node]["qualified_name"]
                    for node in component
                )
            )
    cycles.sort(key=lambda group: (group[0] if group else "", len(group)))

    weak_components = sorted(
        nx.weakly_connected_components(projection),
        key=lambda component: (-len(component), min(component) if component else ""),
    ) if node_count else []
    strong_component_count = nx.number_strongly_connected_components(projection) if node_count else 0
    check_deadline()
    top_components = []
    ranked_components = weak_components[:10]
    component_indices = {
        node_id: component_index
        for component_index, component in enumerate(ranked_components)
        for node_id in component
    }
    component_edge_counts = [0] * len(ranked_components)
    for source, target in projection.edges():
        component_index = component_indices.get(source)
        if component_index is not None and component_indices.get(target) == component_index:
            component_edge_counts[component_index] += 1
    for component_index, component in enumerate(ranked_components):
        check_deadline()
        component_ids = sorted(component)
        top_components.append(
            {
                "node_count": len(component),
                "edge_count": component_edge_counts[component_index],
                "node_ids": component_ids[:100],
                "truncated_node_ids": len(component_ids) > 100,
            }
        )

    isolated_count = sum(1 for node in projection if projection.degree(node) == 0)
    density = (
        sum(1 for source, target in projection.edges() if source != target)
        / (node_count * (node_count - 1))
        if node_count > 1
        else 0.0
    )

    centralities: dict[str, list[dict[str, Any]]] = {}
    algorithm_status: dict[str, Any] = {
        "page_rank": "computed" if node_count <= limits.max_algorithm_nodes else "skipped_node_limit",
        "degree_centrality": "computed",
        "betweenness_centrality": "computed" if node_count <= limits.max_algorithm_nodes else "skipped_node_limit",
        "strongly_connected_components": "computed",
        "weakly_connected_components": "computed",
    }

    def ranking(scores: dict[str, float]) -> list[dict[str, Any]]:
        return [
            {
                "node_id": node_id,
                "qualified_name": graph.nodes[node_id]["qualified_name"],
                "node_type": graph.nodes[node_id]["node_type"],
                "score": round(float(score), 8),
            }
            for node_id, score in sorted(
                scores.items(),
                key=lambda pair: (
                    -pair[1],
                    graph.nodes[pair[0]]["qualified_name"],
                    pair[0],
                ),
            )[:20]
        ]

    def degree_ranking(values: Any) -> list[dict[str, Any]]:
        return [
            {
                "node_id": node_id,
                "qualified_name": graph.nodes[node_id]["qualified_name"],
                "node_type": graph.nodes[node_id]["node_type"],
                "degree": int(degree),
            }
            for node_id, degree in sorted(
                values,
                key=lambda pair: (
                    -pair[1],
                    graph.nodes[pair[0]]["qualified_name"],
                    pair[0],
                ),
            )[:20]
        ]

    degree_rankings = {
        "in_degree": degree_ranking(projection.in_degree()),
        "out_degree": degree_ranking(projection.out_degree()),
    }
    check_deadline()

    if node_count:
        centralities["degree"] = ranking(nx.degree_centrality(projection))
        if node_count <= limits.max_algorithm_nodes:
            try:
                check_deadline()
                centralities["page_rank"] = ranking(
                    _page_rank(projection, alpha=0.85, max_iterations=100, tolerance=1e-6)
                )
                check_deadline()
            except nx.PowerIterationFailedConvergence:
                logger.exception("PageRank did not converge for graph with %d nodes", node_count)
                centralities["page_rank"] = []
                algorithm_status["page_rank"] = "failed_convergence"
            sample_count = min(limits.betweenness_sample_size, node_count)
            centralities["betweenness"] = ranking(
                nx.betweenness_centrality(
                    projection,
                    k=sample_count if sample_count < node_count else None,
                    normalized=True,
                    seed=0,
                )
            )
            check_deadline()
    else:
        centralities = {"degree": [], "page_rank": [], "betweenness": []}
        degree_rankings = {"in_degree": [], "out_degree": []}

    return {
        "total_nodes": node_count,
        "total_edges": edge_count,
        "node_counts_by_type": dict(sorted(node_counts.items())),
        "edge_counts_by_relationship": dict(sorted(edge_counts.items())),
        "internal_dependency_edges": internal_dependencies,
        "external_dependency_edges": external_dependencies,
        "reference_counts": {
            "resolved": reference_counts.get("resolved", 0),
            "ambiguous": reference_counts.get("ambiguous", 0),
            "unresolved": reference_counts.get("unresolved", 0),
            "external": reference_counts.get("external", 0),
        },
        "circular_dependency_groups": cycles,
        "top_connected_components": top_components,
        "critical_component_ranking": top_components,
        "degree_rankings": degree_rankings,
        "centrality_rankings": centralities,
        "graph_density": round(density, 8),
        "component_statistics": {
            "weakly_connected_components": len(weak_components),
            "strongly_connected_components": strong_component_count,
            "isolated_nodes": isolated_count,
            "total_nodes_denominator": node_count,
            "graph_density_definition": (
                "unique directed non-self arcs / (total_nodes * (total_nodes - 1)); "
                "the denominator is zero for fewer than two nodes"
            ),
            "dependency_denominator": "number of DEPENDS_ON edges in the returned graph",
        },
        "algorithm_status": algorithm_status,
        "analysis_duration_ms": round((time.perf_counter() - started) * 1000, 3),
        "definitions": {
            "degree": "Normalized in-degree plus out-degree on a simple directed projection; parallel edges count once.",
            "page_rank": "PageRank on the simple directed projection (alpha=0.85); omitted above max_algorithm_nodes.",
            "betweenness": "Deterministic bounded approximation on the simple directed projection; sample size capped by configuration; omitted above max_algorithm_nodes.",
            "cycles": "Strongly connected module groups using only module-to-module DEPENDS_ON edges; containment is excluded.",
            "components": "Weak and strong components over all returned graph relationships.",
            "critical_components": "Largest weakly connected components by node count; not a risk score.",
            "in_degree": "Number of distinct predecessor nodes in the simple directed projection.",
            "out_degree": "Number of distinct successor nodes in the simple directed projection.",
            "isolated_nodes": "Nodes with no incoming or outgoing neighbor in the simple projection.",
        },
    }
