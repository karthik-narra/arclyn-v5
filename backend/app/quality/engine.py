"""Single-file analysis orchestration with bounded, isolated AST analyzers."""

from __future__ import annotations

import ast
import logging
import time
from typing import Any, Iterable

from .bug_detection import analyze_bugs
from .complexity import analyze_complexity
from .duplicates import analyze_duplicates
from .errors import QualityAnalysisResourceError, QualityAnalysisTimeoutError
from .models import (
    AnalysisBudget,
    FindingCollector,
    QualityThresholds,
    SEVERITY_ORDER,
)
from .security_rules import analyze_security

logger = logging.getLogger(__name__)
QUALITY_CATEGORIES = {"quality", "bug", "security", "duplicates", "graph"}


def _check_ast_size(tree: ast.Module, maximum: int, budget: AnalysisBudget) -> int:
    count = 0
    for _ in ast.walk(tree):
        count += 1
        budget.check()
        if count > maximum:
            raise QualityAnalysisResourceError(
                f"AST contains more than the configured maximum of {maximum} nodes"
            )
    return count


def analyze_file_quality(
    source: str,
    tree: ast.Module,
    path: str,
    thresholds: QualityThresholds,
    categories: Iterable[str],
    timeout_seconds: int = 120,
    max_ast_nodes: int = 250_000,
) -> dict[str, Any]:
    """Run selected analyzers for a parsed file; never evaluates or imports its code."""
    started = time.perf_counter()
    budget = AnalysisBudget(timeout_seconds=timeout_seconds)
    selected = set(categories)
    collector = FindingCollector()
    analyzer_errors: list[dict[str, str]] = []
    file_metrics = None
    duplicate_result: dict[str, Any] = {"groups": [], "candidates": []}
    try:
        ast_node_count = _check_ast_size(tree, max_ast_nodes, budget)
    except QualityAnalysisTimeoutError:
        raise
    except Exception as error:
        logger.error("quality_preflight_failed", extra={"error_type": type(error).__name__})
        return {
            "file_path": path,
            "status": "incomplete",
            "ast_node_count": None,
            "file_metrics": None,
            "findings": [],
            "duplicate_groups": [],
            "duplicate_candidates": [],
            "analyzer_errors": [
                {"analyzer": "ast_preflight", "error_type": type(error).__name__}
            ],
            "analysis_duration_ms": round((time.perf_counter() - started) * 1000, 3),
        }

    analyzers = []
    if "quality" in selected:
        analyzers.append(("quality_metrics", lambda: analyze_complexity(
            tree, source, path, thresholds, collector, budget
        )))
    if "bug" in selected:
        analyzers.append(("bug_detection", lambda: analyze_bugs(
            tree, path, collector, budget
        )))
    if "security" in selected:
        analyzers.append(("security_rules", lambda: analyze_security(
            tree, path, collector, budget
        )))
    if "duplicates" in selected:
        analyzers.append(("duplicate_detection", lambda: analyze_duplicates(
            tree, path, thresholds, collector, budget
        )))

    for analyzer_name, analyzer in analyzers:
        try:
            result = analyzer()
            if analyzer_name == "quality_metrics":
                file_metrics = result
            elif analyzer_name == "duplicate_detection":
                duplicate_result = result
        except QualityAnalysisTimeoutError:
            raise
        except Exception as error:
            logger.error(
                "quality_analyzer_failed",
                extra={"analyzer": analyzer_name, "error_type": type(error).__name__},
            )
            analyzer_errors.append(
                {"analyzer": analyzer_name, "error_type": type(error).__name__}
            )

    budget.check(force=True)
    return {
        "file_path": path,
        "status": "success" if not analyzer_errors else "partial",
        "ast_node_count": ast_node_count,
        "file_metrics": file_metrics,
        "findings": [finding.as_dict() for finding in collector.values()],
        "duplicate_groups": duplicate_result["groups"],
        "duplicate_candidates": duplicate_result["candidates"],
        "analyzer_errors": analyzer_errors,
        "analysis_duration_ms": round((time.perf_counter() - started) * 1000, 3),
    }


def analyze_source_quality(
    source: str,
    path: str = "<source>",
    thresholds: QualityThresholds | None = None,
    categories: Iterable[str] = ("quality", "bug", "security", "duplicates"),
    timeout_seconds: int = 30,
    max_ast_nodes: int = 100_000,
    minimum_severity: str = "Info",
    max_findings: int = 500,
) -> dict[str, Any]:
    """Parse and analyze one source string without executing it."""
    started = time.perf_counter()
    selected_categories = set(categories)
    tree = ast.parse(source.removeprefix("\ufeff"), filename=path, type_comments=True)
    result = analyze_file_quality(
        source,
        tree,
        path,
        thresholds or QualityThresholds(),
        selected_categories,
        timeout_seconds=timeout_seconds,
        max_ast_nodes=max_ast_nodes,
    )
    matching = [
        finding for finding in result["findings"]
        if finding["category"] in selected_categories
        and SEVERITY_ORDER[finding["severity"]] <= SEVERITY_ORDER[minimum_severity]
    ]
    return {
        "file_path": path,
        "file_metrics": result["file_metrics"],
        "findings": matching[:max_findings],
        "duplicate_groups": result["duplicate_groups"],
        "analysis_coverage": {
            "status": result["status"],
            "ast_node_count": result["ast_node_count"],
            "analyzer_errors": result["analyzer_errors"],
            "dynamic_python_behavior_analyzed": False,
            "findings_detected": len(result["findings"]),
            "findings_returned": min(len(matching), max_findings),
            "findings_truncated": len(matching) > max_findings,
            "minimum_severity": minimum_severity,
            "graph_analysis_status": (
                "not_applicable_to_single_file" if "graph" in selected_categories else "not_requested"
            ),
        },
        "analysis_duration_ms": round((time.perf_counter() - started) * 1000, 3),
    }
