"""AST-based complexity and maintainability metrics."""

from __future__ import annotations

import ast
import math
from collections import Counter
from typing import Any

from .models import AnalysisBudget, Finding, FindingCollector, QualityThresholds


_OPERATOR_TYPES = (
    ast.operator,
    ast.unaryop,
    ast.boolop,
    ast.cmpop,
    ast.AugAssign,
)


def _match_decisions(node: ast.Match) -> int:
    # An unguarded wildcard or capture is the fall-through, like an else.
    return sum(
        case.guard is not None
        or not (isinstance(case.pattern, ast.MatchAs) and case.pattern.pattern is None)
        for case in node.cases
    )


class _FunctionFlowVisitor(ast.NodeVisitor):
    def __init__(self, budget: AnalysisBudget) -> None:
        self.budget = budget
        self.cyclomatic = 1
        self.cognitive = 0
        self.max_nesting = 0
        self._nesting = 0

    def _visit_nested(self, statements: list[ast.stmt], decision: bool = True) -> None:
        if decision:
            self._nesting += 1
            self.max_nesting = max(self.max_nesting, self._nesting)
        for statement in statements:
            self.budget.check()
            self.visit(statement)
        if decision:
            self._nesting -= 1

    def visit_FunctionDef(self, _node: ast.FunctionDef) -> None:
        return

    def visit_AsyncFunctionDef(self, _node: ast.AsyncFunctionDef) -> None:
        return

    def visit_ClassDef(self, _node: ast.ClassDef) -> None:
        return

    def visit_If(self, node: ast.If) -> None:
        self.cyclomatic += 1
        self.cognitive += 1 + self._nesting
        self._visit_nested(node.body)
        self._visit_nested(node.orelse)
        self.visit(node.test)

    def visit_For(self, node: ast.For) -> None:
        self.cyclomatic += 1
        self.cognitive += 1 + self._nesting
        self._visit_nested(node.body)
        self._visit_nested(node.orelse)
        self.visit(node.target)
        self.visit(node.iter)

    visit_AsyncFor = visit_For

    def visit_While(self, node: ast.While) -> None:
        self.cyclomatic += 1
        self.cognitive += 1 + self._nesting
        self._visit_nested(node.body)
        self._visit_nested(node.orelse)
        self.visit(node.test)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        self.cyclomatic += 1
        self.cognitive += 1 + self._nesting
        self._visit_nested(node.body)
        if node.type:
            self.visit(node.type)

    def visit_With(self, node: ast.With) -> None:
        self.cognitive += self._nesting
        self._visit_nested(node.body)
        for item in node.items:
            self.visit(item.context_expr)

    visit_AsyncWith = visit_With

    def visit_IfExp(self, node: ast.IfExp) -> None:
        self.cyclomatic += 1
        self.cognitive += 1 + self._nesting
        self.visit(node.test)
        self.visit(node.body)
        self.visit(node.orelse)

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        self.cyclomatic += len(node.values) - 1
        self.cognitive += 1 + self._nesting
        for value in node.values:
            self.visit(value)

    def visit_comprehension(self, node: ast.comprehension) -> None:
        self.cyclomatic += 1
        self.cognitive += 1 + self._nesting
        self._nesting += 1
        self.max_nesting = max(self.max_nesting, self._nesting)
        self.visit(node.target)
        self.visit(node.iter)
        for condition in node.ifs:
            self.cyclomatic += 1
            self.cognitive += 1 + self._nesting
            self.visit(condition)
        self._nesting -= 1

    def visit_Match(self, node: ast.Match) -> None:
        decisions = _match_decisions(node)
        self.cyclomatic += decisions
        self.cognitive += decisions * (1 + self._nesting)
        self.visit(node.subject)
        self._nesting += 1
        self.max_nesting = max(self.max_nesting, self._nesting)
        for case in node.cases:
            if case.guard is not None:
                self.visit(case.guard)
            for statement in case.body:
                self.visit(statement)
        self._nesting -= 1

    def generic_visit(self, node: ast.AST) -> None:
        self.budget.check()
        super().generic_visit(node)


class _DefinitionVisitor(ast.NodeVisitor):
    def __init__(
        self,
        path: str,
        thresholds: QualityThresholds,
        collector: FindingCollector,
        budget: AnalysisBudget,
    ) -> None:
        self.path = path
        self.thresholds = thresholds
        self.collector = collector
        self.budget = budget
        self.scope: list[str] = []
        self.scope_kinds: list[str] = []
        self.functions: list[dict[str, Any]] = []
        self.classes: list[dict[str, Any]] = []

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.budget.check(force=True)
        qualified_name = ".".join([*self.scope, node.name])
        is_method = bool(self.scope_kinds and self.scope_kinds[-1] == "class")
        flow = _FunctionFlowVisitor(self.budget)
        for statement in node.body:
            flow.visit(statement)

        args = node.args
        parameters = [
            *args.posonlyargs,
            *args.args,
            *args.kwonlyargs,
            *([args.vararg] if args.vararg else []),
            *([args.kwarg] if args.kwarg else []),
        ]
        has_staticmethod = any(
            isinstance(decorator, ast.Name) and decorator.id == "staticmethod"
            or isinstance(decorator, ast.Attribute) and decorator.attr == "staticmethod"
            for decorator in node.decorator_list
        )
        has_positional_receiver = bool(args.posonlyargs or args.args)
        receiver_count = int(
            is_method and not has_staticmethod and has_positional_receiver
        )
        parameter_count = len(parameters) - receiver_count
        start = min(
            [node.lineno, *(decorator.lineno for decorator in node.decorator_list)]
        )
        end = getattr(node, "end_lineno", node.lineno)
        details = {
            "qualified_name": qualified_name,
            "start_line": start,
            "end_line": end,
            "line_count": max(1, end - start + 1),
            "cyclomatic_complexity": flow.cyclomatic,
            "cognitive_complexity": flow.cognitive,
            "parameter_count": parameter_count,
            "max_nesting_depth": flow.max_nesting,
            "kind": "method" if is_method else "function",
        }
        self.functions.append(details)

        checks = (
            (
                flow.cyclomatic > self.thresholds.max_cyclomatic_complexity,
                "CQ101",
                "High",
                "Cyclomatic complexity exceeds the configured threshold.",
                f"Cyclomatic complexity is {flow.cyclomatic}.",
                "Split conditional logic into smaller, focused functions.",
            ),
            (
                flow.cognitive > self.thresholds.max_cognitive_complexity,
                "CQ102",
                "Medium",
                "Cognitive complexity exceeds the configured threshold.",
                f"Cognitive complexity is {flow.cognitive}.",
                "Reduce nesting and extract complex branches into named helpers.",
            ),
            (
                details["line_count"] > self.thresholds.max_function_lines,
                "CQ103",
                "Medium",
                "Function length exceeds the configured threshold.",
                f"Function spans {details['line_count']} source lines.",
                "Consider splitting the function by responsibility.",
            ),
            (
                parameter_count > self.thresholds.max_parameters,
                "CQ104",
                "Low",
                "Function has more parameters than the configured threshold.",
                f"Function declares {parameter_count} non-receiver parameters.",
                "Group cohesive arguments into a small domain object where appropriate.",
            ),
            (
                flow.max_nesting > self.thresholds.max_nesting_depth,
                "CQ105",
                "Medium",
                "Control-flow nesting exceeds the configured threshold.",
                f"Maximum control-flow nesting is {flow.max_nesting}.",
                "Use guard clauses or extract nested control flow.",
            ),
        )
        for triggered, rule_id, severity, explanation, evidence, remediation in checks:
            if triggered:
                self.collector.add(
                    Finding(
                        rule_id=rule_id,
                        category="quality",
                        severity=severity,
                        confidence="High",
                        file_path=self.path,
                        start_line=start,
                        end_line=end,
                        related_symbol=qualified_name,
                        explanation=explanation,
                        evidence=evidence,
                        remediation=remediation,
                        cwe=None,
                        detection_method="AST metric threshold",
                        provenance=["quality.metrics"],
                    )
                )

        self.scope.append(node.name)
        self.scope_kinds.append("function")
        self.generic_visit(node)
        self.scope_kinds.pop()
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._function(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        qualified_name = ".".join([*self.scope, node.name])
        direct_methods = [
            item for item in node.body
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        start = min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)])
        end = getattr(node, "end_lineno", node.lineno)
        method_count = len(direct_methods)
        class_lines = max(1, end - start + 1)
        self.classes.append(
            {
                "qualified_name": qualified_name,
                "start_line": start,
                "end_line": end,
                "line_count": class_lines,
                "method_count": method_count,
            }
        )
        if method_count > self.thresholds.max_class_methods:
            self.collector.add(
                Finding(
                    "CQ106", "quality", "Medium", "High", self.path, start, end,
                    qualified_name, "Class has more methods than the configured threshold.",
                    f"Class declares {method_count} direct methods.",
                    "Split cohesive responsibilities into smaller classes.",
                    None, "AST class structure", ["quality.metrics"],
                )
            )
        if class_lines > self.thresholds.max_class_lines:
            self.collector.add(
                Finding(
                    "CQ107", "quality", "Low", "High", self.path, start, end,
                    qualified_name, "Class length exceeds the configured threshold.",
                    f"Class spans {class_lines} source lines.",
                    "Separate unrelated behavior into focused classes.",
                    None, "AST source locations", ["quality.metrics"],
                )
            )
        self.scope.append(node.name)
        self.scope_kinds.append("class")
        self.generic_visit(node)
        self.scope_kinds.pop()
        self.scope.pop()


def _maintainability_index(tree: ast.Module, source: str) -> float:
    operators: Counter[str] = Counter()
    operands: Counter[str] = Counter()
    decisions = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.IfExp, ast.ExceptHandler)):
            decisions += 1
        elif isinstance(node, ast.comprehension):
            decisions += 1 + len(node.ifs)
        elif isinstance(node, ast.BoolOp):
            decisions += len(node.values) - 1
        elif isinstance(node, ast.Match):
            decisions += _match_decisions(node)
        if isinstance(node, _OPERATOR_TYPES):
            operators[type(node).__name__] += 1
        elif isinstance(node, ast.Name):
            operands[node.id] += 1
        elif isinstance(node, ast.Constant):
            operands[type(node.value).__name__] += 1
    total_vocabulary = len(operators) + len(operands)
    total_length = sum(operators.values()) + sum(operands.values())
    volume = total_length * math.log2(total_vocabulary) if total_vocabulary > 1 else 0.0
    nonblank_source_lines = max(1, sum(bool(line.strip()) for line in source.splitlines()))
    volume_term = 5.2 * math.log(max(volume, 1.0))
    index = (
        171.0
        - volume_term
        - 0.23 * decisions
        - 16.2 * math.log(nonblank_source_lines)
    ) * 100 / 171
    return round(max(0.0, min(100.0, index)), 2)


def analyze_complexity(
    tree: ast.Module,
    source: str,
    path: str,
    thresholds: QualityThresholds,
    collector: FindingCollector,
    budget: AnalysisBudget,
) -> dict[str, Any]:
    """Measure code structure; cognitive complexity uses nesting-weighted decisions."""
    visitor = _DefinitionVisitor(path, thresholds, collector, budget)
    visitor.visit(tree)
    maintainability = _maintainability_index(tree, source)
    if maintainability < thresholds.min_maintainability_index:
        collector.add(
            Finding(
                "CQ108", "quality", "Low", "Low", path, 1,
                max(1, len(source.splitlines())), None,
                "Approximate maintainability index is below the configured threshold.",
                f"Approximate maintainability index is {maintainability}/100.",
                "Use this as a comparative signal; review complexity, size, and duplication directly.",
                None, "AST-derived simplified Maintainability Index", ["quality.metrics"],
            )
        )
    return {
        "file_path": path,
        "line_count": len(source.splitlines()),
        "function_count": len(visitor.functions),
        "class_count": len(visitor.classes),
        "maintainability_index": maintainability,
        "functions": sorted(visitor.functions, key=lambda item: (item["start_line"], item["qualified_name"])),
        "classes": sorted(visitor.classes, key=lambda item: (item["start_line"], item["qualified_name"])),
    }


def complexity_summary(
    file_metrics: list[dict[str, Any]],
    max_cyclomatic_complexity: int = 10,
) -> dict[str, Any]:
    functions = [item for file in file_metrics for item in file["functions"]]
    histogram = {"1-5": 0, "6-10": 0, "11-20": 0, "21+": 0}
    cognitive_histogram = {"0-5": 0, "6-10": 0, "11-20": 0, "21+": 0}
    for function in functions:
        score = function["cyclomatic_complexity"]
        bucket = "1-5" if score <= 5 else "6-10" if score <= 10 else "11-20" if score <= 20 else "21+"
        histogram[bucket] += 1
        cognitive_score = function["cognitive_complexity"]
        cognitive_bucket = (
            "0-5" if cognitive_score <= 5 else "6-10" if cognitive_score <= 10
            else "11-20" if cognitive_score <= 20 else "21+"
        )
        cognitive_histogram[cognitive_bucket] += 1
    return {
        "function_count": len(functions),
        "average_cyclomatic_complexity": round(
            sum(item["cyclomatic_complexity"] for item in functions) / len(functions), 2
        ) if functions else 0.0,
        "cyclomatic_distribution": histogram,
        "cognitive_distribution": cognitive_histogram,
        "high_complexity_threshold": max_cyclomatic_complexity,
        "high_complexity_functions": sorted(
            (
                {
                    "file_path": file["file_path"],
                    **function,
                }
                for file in file_metrics
                for function in file["functions"]
                if function["cyclomatic_complexity"] > max_cyclomatic_complexity
            ),
            key=lambda item: (
                -item["cyclomatic_complexity"],
                item["file_path"],
                item["start_line"],
                item["qualified_name"],
            ),
        )[:100],
        "average_maintainability_index": round(
            sum(item["maintainability_index"] for item in file_metrics) / len(file_metrics), 2
        ) if file_metrics else 0.0,
        "maintainability_formula": (
            "Approximate simplified Maintainability Index = max(0, min(100, "
            "(171 - 5.2*ln(AST-derived Halstead-like Volume) - 0.23*AST decision count "
            "- 16.2*ln(nonblank source lines))*100/171)); lower is less maintainable, "
            "not a defect or risk probability. This adapted metric is comparative only."
        ),
        "cognitive_complexity_method": (
            "Each decision adds 1 plus its enclosing control-flow nesting depth; "
            "each boolean-operator run adds 1 plus its enclosing control-flow nesting "
            "depth. Nested function and class bodies are measured separately."
        ),
    }
