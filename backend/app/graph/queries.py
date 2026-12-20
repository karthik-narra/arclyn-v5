"""Reusable, bounded traversal and lookup operations for knowledge graphs."""

from __future__ import annotations

from collections import deque
from typing import Any

from .builder import Graph


def lookup_node(graph: Graph, node_id: str) -> dict[str, Any] | None:
    """Return a shallow node record, or None when the id is absent."""
    if node_id not in graph:
        return None
    return {"id": node_id, **graph.nodes[node_id]}


def _dependency_graph(graph: Graph, incoming: bool = False) -> Graph:
    selected = Graph()
    selected.add_nodes_from(graph.nodes(data=True))
    for source, target, key, data in graph.edges(keys=True, data=True):
        if data.get("relationship") == "DEPENDS_ON":
            selected.add_edge(source, target, key=key, **data)
    return selected.reverse(copy=True) if incoming else selected


def traverse(
    graph: Graph,
    start_id: str,
    depth: int,
    result_limit: int,
    depth_first: bool = False,
    dependency_only: bool = False,
    incoming: bool = False,
) -> dict[str, Any]:
    """Return deterministic BFS/DFS node ids bounded by depth and result count."""
    if start_id not in graph:
        return {"node_ids": [], "truncated": False, "reason": "source_not_found"}
    selected = _dependency_graph(graph, incoming) if dependency_only else graph
    frontier: deque[tuple[str, int]] = deque([(start_id, 0)])
    visited: set[str] = set()
    ordered: list[str] = []
    while frontier and len(ordered) < result_limit:
        node_id, node_depth = frontier.pop() if depth_first else frontier.popleft()
        if node_id in visited:
            continue
        visited.add(node_id)
        ordered.append(node_id)
        if node_depth >= depth:
            continue
        neighbors = sorted(selected.neighbors(node_id), reverse=depth_first)
        for neighbor in neighbors:
            if neighbor not in visited:
                frontier.append((neighbor, node_depth + 1))
    truncated = any(node_id not in visited for node_id, _ in frontier)
    return {
        "node_ids": ordered,
        "truncated": truncated,
        "reason": "max_results" if truncated else None,
    }


def shortest_dependency_path(
    graph: Graph,
    source_id: str,
    target_id: str,
    max_depth: int = 20,
    max_results: int = 1000,
) -> dict[str, Any]:
    """Return one bounded deterministic shortest path over DEPENDS_ON edges."""
    if source_id not in graph or target_id not in graph:
        return {"node_ids": [], "found": False, "reason": "node_not_found"}
    selected = _dependency_graph(graph)
    frontier = deque([(source_id, 0)])
    parents: dict[str, str | None] = {source_id: None}
    depth_limited = False
    while frontier:
        current, current_depth = frontier.popleft()
        if current == target_id:
            path = []
            cursor: str | None = target_id
            while cursor is not None:
                path.append(cursor)
                cursor = parents[cursor]
            ordered_path = list(reversed(path))
            if len(ordered_path) > max_results:
                return {
                    "node_ids": ordered_path[:max_results],
                    "found": True,
                    "reason": "max_results",
                    "truncated": True,
                }
            return {"node_ids": ordered_path, "found": True, "reason": None}
        if current_depth >= max_depth:
            depth_limited = depth_limited or any(child not in parents for child in selected.successors(current))
            continue
        for neighbor in sorted(selected.successors(current)):
            if neighbor not in parents:
                parents[neighbor] = current
                frontier.append((neighbor, current_depth + 1))
    return {
        "node_ids": [],
        "found": False,
        "reason": "max_depth" if depth_limited else "no_dependency_path",
    }


def neighborhood(
    graph: Graph,
    node_id: str,
    depth: int,
    result_limit: int,
) -> dict[str, Any]:
    """Return bounded undirected-radius node IDs around a selected node."""
    if node_id not in graph:
        return {"node_ids": [], "truncated": False, "reason": "source_not_found"}
    neighbors = graph.to_undirected(as_view=True)
    return traverse(neighbors, node_id, depth, result_limit)


def execute_query(graph: Graph, query: dict[str, Any]) -> dict[str, Any]:
    """Run a validated graph query request against a constructed graph."""
    kind = query["kind"]
    source_id = query["source_id"]
    if kind == "shortest_path":
        target_id = query.get("target_id")
        if target_id is None:
            return {"node_ids": [], "found": False, "reason": "target_id_required"}
        return shortest_dependency_path(
            graph,
            source_id,
            target_id,
            max_depth=query["max_depth"],
            max_results=query["max_results"],
        )
    if kind == "incoming_dependencies":
        return traverse(
            graph,
            source_id,
            query["max_depth"],
            query["max_results"],
            dependency_only=True,
            incoming=True,
        )
    if kind == "outgoing_dependencies":
        return traverse(
            graph,
            source_id,
            query["max_depth"],
            query["max_results"],
            dependency_only=True,
        )
    if kind == "neighborhood":
        return neighborhood(graph, source_id, query["max_depth"], query["max_results"])
    return traverse(
        graph,
        source_id,
        query["max_depth"],
        query["max_results"],
        depth_first=kind == "dfs",
    )
