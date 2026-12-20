"""Graph-aware quality observations using Phase 3 static relationships."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

import networkx as nx

from ..graph.builder import Graph
from .models import Finding, FindingCollector, QualityThresholds


def _emit_graph_finding(
    collector: FindingCollector,
    rule_id: str,
    path: str,
    line: int,
    symbol: str | None,
    explanation: str,
    evidence: str,
    severity: str,
    confidence: str,
    remediation: str | None = None,
) -> None:
    collector.add(
        Finding(
            rule_id=rule_id,
            category="graph",
            severity=severity,  # type: ignore[arg-type]
            confidence=confidence,  # type: ignore[arg-type]
            file_path=path,
            start_line=max(1, line),
            end_line=max(1, line),
            related_symbol=symbol,
            explanation=explanation,
            evidence=evidence,
            remediation=remediation or "Review dependency boundaries and ownership; this is a structural signal, not a risk score.",
            cwe=None,
            detection_method="Phase 3 dependency graph",
            provenance=["quality.graph_analysis"],
        )
    )


def analyze_graph_quality(
    graph: Graph,
    graph_metadata: dict[str, Any],
    graph_metrics: dict[str, Any],
    thresholds: QualityThresholds,
    current_findings: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[Finding]]:
    graph_findings = FindingCollector()
    module_nodes = {
        node_id: data
        for node_id, data in graph.nodes(data=True)
        if data.get("node_type") == "Module"
    }
    dependency_graph = nx.DiGraph()
    dependency_graph.add_nodes_from(sorted(module_nodes))
    for source, target, edge in graph.edges(data=True):
        if (
            edge.get("relationship") == "DEPENDS_ON"
            and source in module_nodes
            and target in module_nodes
        ):
            dependency_graph.add_edge(source, target)

    incoming: Counter[str] = Counter()
    outgoing: Counter[str] = Counter()
    for source, target in dependency_graph.edges():
        outgoing[source] += 1
        incoming[target] += 1

    high_coupling: list[dict[str, Any]] = []
    truncated = bool(graph_metadata.get("truncation_reasons"))
    diagnostics_truncated = bool(graph_metadata.get("diagnostics_truncated"))
    for node_id in sorted(module_nodes):
        data = module_nodes[node_id]
        path = data.get("path") or ""
        name = data.get("qualified_name") or ""
        out_count = outgoing[node_id]
        in_count = incoming[node_id]
        if out_count > thresholds.max_module_dependencies:
            high_coupling.append(
                {"module": name, "file_path": path, "incoming": in_count, "outgoing": out_count}
            )
            _emit_graph_finding(
                graph_findings,
                "CQG101",
                path,
                data.get("line", 1),
                name,
                "Module has more outgoing internal dependencies than the configured threshold.",
                f"Observed {out_count} distinct internal module dependencies.",
                "Medium",
                "Low" if truncated else "High",
            )
        if in_count > thresholds.max_incoming_dependencies:
            _emit_graph_finding(
                graph_findings,
                "CQG102",
                path,
                data.get("line", 1),
                name,
                "Module has more incoming internal dependencies than the configured threshold.",
                f"Observed {in_count} distinct incoming module dependencies.",
                "Medium",
                "Low" if truncated else "High",
            )

    cycles = graph_metrics.get("circular_dependency_groups", [])
    module_by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for data in module_nodes.values():
        module_by_name[str(data.get("qualified_name", ""))].append(data)
    for group in cycles:
        names = sorted(group)
        nodes = [node for name in names for node in module_by_name.get(name, [])]
        if not nodes:
            continue
        path = sorted(str(node.get("path") or "") for node in nodes)[0]
        _emit_graph_finding(
            graph_findings,
            "CQG103",
            path,
            1,
            ", ".join(names),
            "Static module dependency graph contains a circular dependency group.",
            f"Cycle group contains {len(names)} modules: {', '.join(names[:8])}.",
            "Medium",
            "Low" if truncated else "High",
        )

    potentially_unused: list[dict[str, Any]] = []
    if not truncated:
        for node_id, data in sorted(graph.nodes(data=True), key=lambda item: item[0]):
            if data.get("node_type") not in {"Function", "Method"}:
                continue
            name = str(data.get("qualified_name", ""))
            short_name = name.rsplit(".", 1)[-1]
            if not short_name.startswith("_") or short_name.startswith("__"):
                continue
            if any(
                edge.get("relationship") in {"CALLS", "REFERENCES"}
                for _, _, edge in graph.in_edges(node_id, data=True)
            ):
                continue
            path = str(data.get("path") or "")
            if not path or path.endswith("__init__.py"):
                continue
            record = {
                "qualified_name": name,
                "file_path": path,
                "line": data.get("line", 1),
            }
            potentially_unused.append(record)
            _emit_graph_finding(
                graph_findings,
                "CQG104",
                path,
                data.get("line", 1),
                name,
                "Private function has no incoming statically resolved call or reference.",
                "Only static repository references are considered; reflection, entry points, decorators, and dynamic dispatch may be invisible.",
                "Low",
                "Low",
                "Review known dynamic entry points before removal; this finding is not proof of dead code.",
            )

    module_id_by_path = {
        str(data.get("path")): node_id
        for node_id, data in module_nodes.items()
        if data.get("path")
    }
    component_graph = dependency_graph.to_undirected()
    components = sorted(
        nx.connected_components(component_graph),
        key=lambda component: (min(component) if component else "", -len(component)),
    )
    issue_counts: Counter[int] = Counter()
    component_index = {
        node_id: index for index, component in enumerate(components) for node_id in component
    }
    for finding in current_findings:
        module_id = module_id_by_path.get(finding.get("file_path", ""))
        if module_id is not None:
            issue_counts[component_index[module_id]] += 1
    clustered_components = []
    for index, count in sorted(issue_counts.items()):
        if count < 3:
            continue
        component = components[index]
        names = sorted(
            str(module_nodes[node_id].get("qualified_name", ""))
            for node_id in component
        )
        file_paths = sorted(
            str(module_nodes[node_id].get("path", ""))
            for node_id in component
            if module_nodes[node_id].get("path")
        )
        if not file_paths:
            continue
        clustered_components.append(
            {"module_count": len(component), "finding_count": count, "modules": names[:50]}
        )
        _emit_graph_finding(
            graph_findings,
            "CQG105",
            file_paths[0],
            1,
            names[0] if names else None,
            "A dependency-connected module component contains multiple quality or security findings.",
            f"Component has {len(component)} modules and {count} findings; this is not a risk score.",
            "Low",
            "Low" if truncated else "Medium",
            "Review whether the findings share a common maintainability cause before prioritizing fixes.",
        )

    return (
        {
            "module_dependency_count_denominator": len(dependency_graph.edges()),
            "high_coupling_modules": sorted(
                high_coupling,
                key=lambda item: (-item["outgoing"], -item["incoming"], item["module"]),
            )[:100],
            "circular_dependency_groups": cycles,
            "potentially_unused_internal_symbols": potentially_unused[:500],
            "components_with_multiple_findings": clustered_components[:100],
            "unused_symbol_analysis_status": "skipped_graph_truncated" if truncated else "static_candidate_analysis",
            "graph_truncated": truncated,
            "resolution_diagnostics_truncated": diagnostics_truncated,
            "truncation_reasons": sorted(graph_metadata.get("truncation_reasons", [])),
            "definitions": {
                "module_coupling": (
                    "Distinct internal module-to-module DEPENDS_ON edges in the returned graph; "
                    "external packages and containment edges are excluded."
                ),
                "potentially_unused_internal_symbols": (
                    "Private functions with no resolved incoming CALLS or REFERENCES edge. "
                    "This is a low-confidence candidate because dynamic Python behavior is not modeled."
                ),
                "components_with_multiple_findings": (
                    "Undirected connected components of module-only DEPENDS_ON edges containing at least "
                    "three already detected quality/security findings; not a risk score."
                ),
            },
        },
        graph_findings.values(),
    )
