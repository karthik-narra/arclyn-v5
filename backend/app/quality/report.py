"""Repository quality report aggregation and response-size controls."""

from __future__ import annotations

import time
from collections import Counter
from typing import Any

from ..graph.algorithms import analyze_graph
from ..graph.builder import Graph, GraphBuildLimits
from ..redaction import redact_analysis_payload
from .complexity import complexity_summary
from .duplicates import aggregate_duplicate_candidates, duplicate_findings
from .graph_aware import analyze_graph_quality
from .models import (
    Finding,
    FindingCollector,
    QualityThresholds,
    SEVERITY_ORDER,
)


def _finding_from_dict(record: dict[str, Any]) -> Finding:
    return Finding(
        rule_id=record["rule_id"],
        category=record["category"],
        severity=record["severity"],
        confidence=record["confidence"],
        file_path=record["file_path"],
        start_line=record["start_line"],
        end_line=record["end_line"],
        related_symbol=record.get("related_symbol"),
        explanation=record["explanation"],
        evidence=record["evidence"],
        remediation=record["remediation"],
        cwe=record.get("cwe"),
        detection_method=record["detection_method"],
        provenance=record.get("provenance", []),
        issue_id=record.get("issue_id", ""),
    )


def _file_error_type(file: dict[str, Any]) -> str:
    message = file.get("error", {}).get("message")
    return {
        "Invalid Python syntax.": "SyntaxError",
        "File could not be read.": "FileReadError",
        "File analysis timed out.": "AnalysisTimeout",
        "File analysis failed.": "FileAnalysisError",
    }.get(message, "FileAnalysisError")


def build_repository_quality_report(
    repository_analysis: dict[str, Any],
    thresholds: QualityThresholds,
    categories: set[str],
    minimum_severity: str,
    max_findings: int,
    max_file_reports: int,
    graph: Graph | None = None,
    graph_metadata: dict[str, Any] | None = None,
    graph_limits: GraphBuildLimits | None = None,
) -> dict[str, Any]:
    """Aggregate redacted findings and bounded graph/complexity metrics."""
    started = time.perf_counter()
    collector = FindingCollector()
    file_metrics: list[dict[str, Any]] = []
    duplicate_candidates: list[dict[str, Any]] = []
    analyzer_errors: list[dict[str, Any]] = []
    quality_file_status: Counter[str] = Counter()

    for file in repository_analysis.get("files", []):
        quality = file.get("quality_analysis")
        if quality is None:
            if file.get("status") == "failed":
                analyzer_errors.append(
                    {
                        "file_path": file.get("path", ""),
                        "analyzer": "python_parser",
                        "error_type": _file_error_type(file),
                    }
                )
            continue
        quality_file_status[quality.get("status", "unknown")] += 1
        if quality.get("file_metrics") is not None:
            file_metrics.append(quality["file_metrics"])
        duplicate_candidates.extend(quality.get("duplicate_candidates", []))
        analyzer_errors.extend(
            {
                "file_path": file.get("path", ""),
                **error,
            }
            for error in quality.get("analyzer_errors", [])
        )
        for finding in quality.get("findings", []):
            if (
                finding.get("category") == "duplicates"
                and "duplicates" in categories
                and not any(
                    error.get("analyzer") == "duplicate_detection"
                    for error in quality.get("analyzer_errors", [])
                )
            ):
                continue
            collector.add(_finding_from_dict(finding))

    duplicate_groups = aggregate_duplicate_candidates(duplicate_candidates) if "duplicates" in categories else []
    for finding in duplicate_findings(duplicate_groups):
        collector.add(finding)

    graph_metrics = None
    graph_analysis = {
        "status": "skipped_by_category" if "graph" not in categories else "unavailable",
        "truncated": False,
        "truncation_reasons": [],
    }
    if "graph" in categories and graph is not None and graph_metadata is not None and graph_limits is not None:
        graph_metrics = analyze_graph(graph, graph_metadata.get("reference_counts", {}), graph_limits)
        graph_metrics["circular_dependency_groups_truncated"] = (
            len(graph_metrics["circular_dependency_groups"]) > 500
        )
        graph_metrics["circular_dependency_groups"] = graph_metrics["circular_dependency_groups"][:500]
        graph_result, graph_findings = analyze_graph_quality(
            graph,
            graph_metadata,
            graph_metrics,
            thresholds,
            [finding.as_dict() for finding in collector.values()],
        )
        graph_analysis = {
            "status": (
                "partial"
                if graph_result["graph_truncated"]
                else "complete_with_truncated_resolution_diagnostics"
                if graph_result["resolution_diagnostics_truncated"]
                else "complete"
            ),
            **graph_result,
        }
        for finding in graph_findings:
            collector.add(finding)

    all_findings = collector.values()
    matching = [
        finding for finding in all_findings
        if finding.category in categories
        and SEVERITY_ORDER[finding.severity] <= SEVERITY_ORDER[minimum_severity]
    ]
    returned = matching[:max_findings]
    by_severity = Counter(finding.severity for finding in all_findings)
    by_category = Counter(finding.category for finding in all_findings)
    most_affected = Counter(finding.file_path for finding in all_findings)

    metrics = repository_analysis.get("metrics", {})
    file_metrics.sort(key=lambda item: item["file_path"])
    complexity = complexity_summary(file_metrics, thresholds.max_cyclomatic_complexity)
    quality_summary = {
        "total_analyzed_python_files": metrics.get("successful_files", 0),
        "quality_analyzed_files": sum(quality_file_status.values()),
        "files_with_metrics": len(file_metrics),
        "total_source_lines": sum(item["line_count"] for item in file_metrics),
        "total_functions": sum(item["function_count"] for item in file_metrics),
        "total_classes": sum(item["class_count"] for item in file_metrics),
        **complexity,
    }
    coverage = {
        "discovered_python_files": metrics.get("analyzed_python_files", 0),
        "successfully_parsed_files": metrics.get("successful_files", 0),
        "quality_file_status_counts": dict(sorted(quality_file_status.items())),
        "files_with_analyzer_errors": len({item.get("file_path") for item in analyzer_errors}),
        "analyzer_error_count": len(analyzer_errors),
        "skipped_file_count": metrics.get("skipped_files", 0),
        "dynamic_python_behavior_analyzed": False,
        "graph": (
            {
                "status": graph_analysis["status"],
                "nodes": graph.number_of_nodes() if graph is not None else 0,
                "edges": graph.number_of_edges() if graph is not None else 0,
                "truncated": graph_analysis.get("graph_truncated", False),
                "resolution_diagnostics_truncated": graph_analysis.get(
                    "resolution_diagnostics_truncated", False
                ),
                "truncation_reasons": graph_analysis.get("truncation_reasons", []),
            }
        ),
    }
    result = {
        "repository": repository_analysis.get("repository"),
        "analysis": repository_analysis.get("analysis"),
        "metrics": {
            "total_findings": len(all_findings),
            "returned_findings": len(returned),
            "findings_truncated": len(matching) > max_findings,
            "findings_by_severity": {
                severity: by_severity.get(severity, 0)
                for severity in ("Critical", "High", "Medium", "Low", "Info")
            },
            "findings_by_category": dict(sorted(by_category.items())),
            "most_affected_files": [
                {"file_path": path, "finding_count": count}
                for path, count in sorted(
                    most_affected.items(),
                    key=lambda item: (-item[1], item[0]),
                )[:20]
            ],
            "quality": quality_summary,
        },
        "findings": [finding.as_dict() for finding in returned],
        "security_findings": [
            finding.as_dict() for finding in matching if finding.category == "security"
        ][:100],
        "security_findings_truncated": sum(
            finding.category == "security" for finding in matching
        ) > 100,
        "complexity": complexity,
        "duplicate_groups": duplicate_groups[:500],
        "duplicate_groups_truncated": len(duplicate_groups) > 500,
        "graph_analysis": graph_analysis,
        "graph_metrics": graph_metrics,
        "file_metrics": file_metrics[:max_file_reports],
        "file_metrics_truncated": len(file_metrics) > max_file_reports,
        "analysis_coverage": coverage,
        "skipped_files": repository_analysis.get("skipped", [])[:100],
        "skipped_files_truncated": len(repository_analysis.get("skipped", [])) > 100,
        "analyzer_errors": analyzer_errors[:500],
        "analyzer_errors_truncated": len(analyzer_errors) > 500,
        "filters": {
            "categories": sorted(categories),
            "minimum_severity": minimum_severity,
        },
    }
    result = redact_analysis_payload(result)
    duration_ms = round((time.perf_counter() - started) * 1000, 3)
    result["report_duration_ms"] = duration_ms
    result["metrics"]["analysis_duration_ms"] = duration_ms
    return result
