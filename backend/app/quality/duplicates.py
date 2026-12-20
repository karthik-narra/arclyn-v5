"""Bounded exact and alpha-normalized AST duplicate detection."""

from __future__ import annotations

import ast
import copy
import hashlib
from collections import defaultdict
from typing import Any

from .models import AnalysisBudget, Finding, FindingCollector, QualityThresholds


class _AlphaRenamer(ast.NodeTransformer):
    def __init__(self, local_names: set[str]) -> None:
        self.local_names = local_names
        self.names: dict[str, str] = {}

    def visit_Name(self, node: ast.Name) -> ast.AST:
        if node.id in self.local_names:
            node.id = self.names.setdefault(node.id, f"<local_{len(self.names)}>")
        return node

    def visit_arg(self, node: ast.arg) -> ast.AST:
        if node.arg in self.local_names:
            node.arg = self.names.setdefault(node.arg, f"<local_{len(self.names)}>")
        return node

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        node.name = "<function>"
        return self.generic_visit(node)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node: ast.ClassDef) -> ast.AST:
        node.name = "<class>"
        return self.generic_visit(node)


def _function_records(tree: ast.Module, budget: AnalysisBudget) -> list[dict[str, Any]]:
    functions: list[dict[str, Any]] = []
    scopes: list[str] = []

    class Collector(ast.NodeVisitor):
        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            budget.check()
            name = ".".join([*scopes, node.name])
            start = min([node.lineno, *(item.lineno for item in node.decorator_list)])
            end = getattr(node, "end_lineno", node.lineno)
            functions.append(
                {
                    "node": node,
                    "qualified_name": name,
                    "start_line": start,
                    "end_line": end,
                    "line_count": max(1, end - start + 1),
                }
            )
            scopes.append(node.name)
            self.generic_visit(node)
            scopes.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            scopes.append(node.name)
            self.generic_visit(node)
            scopes.pop()

    Collector().visit(tree)
    return functions


def _normalized_fingerprint(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    local_names = {
        child.id for child in ast.walk(node)
        if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store)
    }
    local_names.update(child.arg for child in ast.walk(node) if isinstance(child, ast.arg))
    for child in ast.walk(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            local_names.add(child.name)
    body = copy.deepcopy(node.body)
    renamer = _AlphaRenamer(local_names)
    args = node.args
    parameters = [*args.posonlyargs, *args.args]
    if args.vararg:
        parameters.append(args.vararg)
    parameters.extend(args.kwonlyargs)
    if args.kwarg:
        parameters.append(args.kwarg)
    # Preserve parameter position even when the second argument is used first.
    for index, parameter in enumerate(parameters):
        renamer.names[parameter.arg] = f"<arg_{index}>"
    normalized = renamer.visit(ast.Module(body=body, type_ignores=[]))
    return ast.dump(normalized, include_attributes=False)


def analyze_duplicates(
    tree: ast.Module,
    path: str,
    thresholds: QualityThresholds,
    collector: FindingCollector,
    budget: AnalysisBudget,
) -> dict[str, Any]:
    candidates = duplicate_candidates(tree, path, thresholds, budget)
    groups = aggregate_duplicate_candidates(candidates)
    for finding in duplicate_findings(groups):
        collector.add(finding)
    return {"groups": groups, "candidates": candidates}


def duplicate_candidates(
    tree: ast.Module,
    path: str,
    thresholds: QualityThresholds,
    budget: AnalysisBudget,
) -> list[dict[str, Any]]:
    records = [
        record for record in _function_records(tree, budget)
        if record["line_count"] + len(record["node"].body) >= thresholds.min_duplicate_lines
    ]
    candidates = []
    for record in records:
        budget.check(force=True)
        node = record["node"]
        exact = ast.dump(ast.Module(body=node.body, type_ignores=[]), include_attributes=False)
        normalized = _normalized_fingerprint(node)
        candidates.append(
            {
                "file_path": path,
                "qualified_name": record["qualified_name"],
                "start_line": record["start_line"],
                "end_line": record["end_line"],
                "line_count": record["line_count"],
                "exact_fingerprint": hashlib.sha256(exact.encode("utf-8")).hexdigest(),
                "normalized_fingerprint": hashlib.sha256(normalized.encode("utf-8")).hexdigest(),
            }
        )
    return candidates


def _location_key(record: dict[str, Any]) -> tuple[str, int, str]:
    return record["file_path"], record["start_line"], record["qualified_name"]


def aggregate_duplicate_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    exact: dict[str, list[dict[str, Any]]] = defaultdict(list)
    normalized: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for candidate in candidates:
        exact[candidate["exact_fingerprint"]].append(candidate)
        normalized[candidate["normalized_fingerprint"]].append(candidate)
    groups: list[dict[str, Any]] = []
    normalized_groups = [
        (fingerprint, members)
        for fingerprint, members in normalized.items()
        if len(members) >= 2
        and len({member["exact_fingerprint"] for member in members}) > 1
    ]
    normalized_ids = {fingerprint for fingerprint, _ in normalized_groups}
    for fingerprint, members in exact.items():
        if len(members) < 2:
            continue
        fingerprints = {member["normalized_fingerprint"] for member in members}
        if len(fingerprints) == 1 and fingerprints <= normalized_ids:
            continue
        groups.append(_group_record("exact_ast", fingerprint, members))
    for fingerprint, members in normalized_groups:
        groups.append(_group_record("normalized_ast", fingerprint, members))
    return sorted(
        groups,
        key=lambda group: (
            group["kind"],
            group["members"][0]["file_path"],
            group["members"][0]["start_line"],
            group["group_id"],
        ),
    )


def _group_record(
    kind: str,
    fingerprint: str,
    members: list[dict[str, Any]],
) -> dict[str, Any]:
    safe_members = sorted(
        [
            {
                key: member[key]
                for key in ("file_path", "qualified_name", "start_line", "end_line", "line_count")
            }
            for member in members
        ],
        key=_location_key,
    )
    group_id = hashlib.sha256(f"{kind}\0{fingerprint}".encode("utf-8")).hexdigest()[:20]
    return {
        "group_id": group_id,
        "kind": kind,
        "member_count": len(safe_members),
        "line_count": min(member["line_count"] for member in safe_members),
        "members": safe_members,
    }


def duplicate_findings(groups: list[dict[str, Any]]) -> list[Finding]:
    findings: list[Finding] = []
    for group in groups:
        members = group["members"]
        leader = members[0]
        for member in members[1:]:
            findings.append(
                Finding(
                    rule_id="CQ201" if group["kind"] == "exact_ast" else "CQ202",
                    category="duplicates",
                    severity="Medium" if group["kind"] == "exact_ast" else "Low",
                    confidence="High" if group["kind"] == "exact_ast" else "Medium",
                    file_path=member["file_path"],
                    start_line=member["start_line"],
                    end_line=member["end_line"],
                    related_symbol=member["qualified_name"],
                    explanation=(
                        "Function body is an exact AST duplicate of another function."
                        if group["kind"] == "exact_ast"
                        else "Function body matches another function after local-name normalization."
                    ),
                    evidence=(
                        f"Duplicate group {group['group_id']} contains {len(members)} function bodies; "
                        f"representative at {leader['file_path']}:{leader['start_line']}."
                    ),
                    remediation="Consolidate shared behavior when doing so preserves clear ownership and semantics.",
                    cwe=None,
                    detection_method=f"{group['kind']} structural fingerprint",
                    provenance=["quality.duplicate_detection"],
                )
            )
    return findings
