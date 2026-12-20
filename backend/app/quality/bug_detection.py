"""Evidence-based Python bug and maintainability pattern detectors."""

from __future__ import annotations

import ast
import builtins
from pathlib import PurePosixPath

from .models import AnalysisBudget, Finding, FindingCollector

_BUILTIN_NAMES = frozenset(dir(builtins))


def _emit(
    collector: FindingCollector,
    rule_id: str,
    path: str,
    node: ast.AST,
    symbol: str | None,
    explanation: str,
    evidence: str,
    remediation: str,
    severity: str = "Medium",
    confidence: str = "High",
) -> None:
    collector.add(
        Finding(
            rule_id=rule_id,
            category="bug",
            severity=severity,  # type: ignore[arg-type]
            confidence=confidence,  # type: ignore[arg-type]
            file_path=path,
            start_line=getattr(node, "lineno", 1),
            end_line=getattr(node, "end_lineno", getattr(node, "lineno", 1)),
            related_symbol=symbol,
            explanation=explanation,
            evidence=evidence,
            remediation=remediation,
            cwe=None,
            detection_method="Python AST rule",
            provenance=["quality.bug_detection"],
        )
    )


def _literal_key(node: ast.AST):
    try:
        value = ast.literal_eval(node)
        hash(value)
        return (value,)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return None


def _always_terminates(statement: ast.stmt) -> bool:
    if isinstance(statement, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
        return True
    if isinstance(statement, ast.If) and statement.orelse:
        return (
            _always_terminates(statement.body[-1])
            and _always_terminates(statement.orelse[-1])
        )
    return False


class _UnreachableVisitor(ast.NodeVisitor):
    def __init__(self, path: str, collector: FindingCollector, budget: AnalysisBudget) -> None:
        self.path = path
        self.collector = collector
        self.budget = budget
        self.scope: list[str] = []

    @property
    def symbol(self) -> str | None:
        return ".".join(self.scope) or None

    def _block(self, statements: list[ast.stmt]) -> None:
        terminated = False
        for statement in statements:
            self.budget.check()
            if terminated:
                _emit(
                    self.collector,
                    "BUG006",
                    self.path,
                    statement,
                    self.symbol,
                    "Statement follows an unconditional control-flow terminator in the same block.",
                    f"Unreachable statement begins at line {statement.lineno}.",
                    "Remove the statement or move it before the terminating statement.",
                    confidence="High",
                )
            self.visit(statement)
            terminated = terminated or _always_terminates(statement)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.scope.append(node.name)
        self._block(node.body)
        self.scope.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope.append(node.name)
        self._block(node.body)
        self.scope.pop()

    def visit_If(self, node: ast.If) -> None:
        self.visit(node.test)
        self._block(node.body)
        self._block(node.orelse)

    def visit_For(self, node: ast.For) -> None:
        self.visit(node.iter)
        self._block(node.body)
        self._block(node.orelse)

    visit_AsyncFor = visit_For

    def visit_While(self, node: ast.While) -> None:
        self.visit(node.test)
        self._block(node.body)
        self._block(node.orelse)

    def visit_With(self, node: ast.With) -> None:
        for item in node.items:
            self.visit(item.context_expr)
        self._block(node.body)

    visit_AsyncWith = visit_With

    def visit_Try(self, node: ast.Try) -> None:
        self._block(node.body)
        for handler in node.handlers:
            self.visit(handler.type) if handler.type else None
            self._block(handler.body)
        self._block(node.orelse)
        self._block(node.finalbody)

    visit_TryStar = visit_Try

    def visit_Module(self, node: ast.Module) -> None:
        self._block(node.body)

    def visit_Match(self, node: ast.Match) -> None:
        self.visit(node.subject)
        for case in node.cases:
            if case.guard:
                self.visit(case.guard)
            self._block(case.body)


class _BugVisitor(ast.NodeVisitor):
    def __init__(
        self,
        tree: ast.Module,
        path: str,
        collector: FindingCollector,
        budget: AnalysisBudget,
    ) -> None:
        self.path = path
        self.collector = collector
        self.budget = budget
        self.scope: list[str] = []
        self.scope_ids: list[int] = []
        self.scope_kinds: list[str] = []
        self.load_scopes: dict[str, list[tuple[int, ...]]] = {}
        self.exported_names: set[str] = set()
        self.imports: list[tuple[str, str, ast.AST, tuple[int, ...], str, bool]] = []
        self.bound_names: set[tuple[str, int]] = set()
        self.with_context_calls = {
            id(item.context_expr)
            for node in ast.walk(tree)
            if isinstance(node, (ast.With, ast.AsyncWith))
            for item in node.items
        }
        self.assigned_call_names: dict[int, set[str]] = {}
        self.closed_names: dict[tuple[int, ...], dict[str, int]] = {}
        self.open_handles: list[tuple[ast.Call, tuple[int, ...], str | None]] = []
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.Assign, ast.AnnAssign))
                and any(
                    isinstance(target, ast.Name) and target.id == "__all__"
                    for target in (
                        node.targets if isinstance(node, ast.Assign) else [node.target]
                    )
                )
            ):
                value = node.value
                if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
                    self.exported_names.update(
                        item.value for item in value.elts
                        if isinstance(item, ast.Constant) and isinstance(item.value, str)
                    )
            targets = (
                node.targets if isinstance(node, ast.Assign)
                else [node.target] if isinstance(node, ast.AnnAssign)
                else []
            )
            value = getattr(node, "value", None)
            if isinstance(value, ast.Call):
                self.assigned_call_names[id(value)] = {
                    target.id for target in targets if isinstance(target, ast.Name)
                }

    @property
    def symbol(self) -> str | None:
        return ".".join(self.scope) or None

    def _mutable_default(self, default: ast.expr) -> bool:
        if isinstance(default, (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)):
            return True
        if isinstance(default, ast.Tuple):
            return any(self._mutable_default(item) for item in default.elts)
        if isinstance(default, ast.Call):
            function_name = (
                default.func.id
                if isinstance(default.func, ast.Name)
                else default.func.attr
                if isinstance(default.func, ast.Attribute)
                else ""
            )
            return function_name in {
                "list",
                "dict",
                "set",
                "bytearray",
                "defaultdict",
                "OrderedDict",
                "deque",
                "Counter",
            }
        return False

    def _check_defaults(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        positional = [*node.args.posonlyargs, *node.args.args]
        defaults = list(zip(positional[-len(node.args.defaults):], node.args.defaults)) if node.args.defaults else []
        defaults.extend(zip(node.args.kwonlyargs, node.args.kw_defaults))
        for argument, default in defaults:
            if default is not None and self._mutable_default(default):
                _emit(
                    self.collector,
                    "BUG001",
                    self.path,
                    default,
                    f"{self.symbol}.{node.name}.{argument.arg}" if self.symbol else f"{node.name}.{argument.arg}",
                    "Mutable default value is shared by calls to this function.",
                    f"Parameter '{argument.arg}' has a mutable default expression.",
                    "Use None as the default and create a fresh value inside the function.",
                )

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        if node.name in _BUILTIN_NAMES:
            self._shadow(node, node.name)
        self._check_defaults(node)
        self.scope.append(node.name)
        self.scope_ids.append(id(node))
        self.scope_kinds.append("function")
        self.generic_visit(node)
        self.scope_kinds.pop()
        self.scope_ids.pop()
        self.scope.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        if node.name in _BUILTIN_NAMES:
            self._shadow(node, node.name)
        self.scope.append(node.name)
        self.scope_ids.append(id(node))
        self.scope_kinds.append("class")
        self.generic_visit(node)
        self.scope_kinds.pop()
        self.scope_ids.pop()
        self.scope.pop()

    def _shadow(self, node: ast.AST, name: str) -> None:
        line = getattr(node, "lineno", 1)
        key = (name, line)
        if key in self.bound_names:
            return
        self.bound_names.add(key)
        _emit(
            self.collector,
            "BUG005",
            self.path,
            node,
            self.symbol,
            "A name shadows a Python built-in.",
            f"Binding '{name}' shadows a built-in name.",
            "Choose a domain-specific name that does not hide the built-in.",
            severity="Low",
            confidence="High",
        )

    def visit_arg(self, node: ast.arg) -> None:
        if node.arg in _BUILTIN_NAMES:
            self._shadow(node, node.arg)
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Store) and node.id in _BUILTIN_NAMES:
            self._shadow(node, node.id)
        elif isinstance(node.ctx, ast.Load):
            self.load_scopes.setdefault(node.id, []).append(tuple(self.scope_ids))

    def _record_import(
        self,
        binding: str,
        original: str,
        node: ast.AST,
        future_annotations: bool = False,
    ) -> None:
        scope_kind = self.scope_kinds[-1] if self.scope_kinds else "module"
        self.imports.append(
            (
                binding,
                original,
                node,
                tuple(self.scope_ids),
                scope_kind,
                future_annotations,
            )
        )

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            name = alias.asname or alias.name.split(".", 1)[0]
            self._record_import(name, alias.name, alias)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name != "*":
                self._record_import(
                    alias.asname or alias.name,
                    alias.name,
                    alias,
                    future_annotations=(
                        node.module == "__future__" and alias.name == "annotations"
                    ),
                )
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        broad = node.type is None or (
            isinstance(node.type, ast.Name)
            and node.type.id in {"Exception", "BaseException"}
        )
        if node.type is None or (
            isinstance(node.type, ast.Name) and node.type.id == "BaseException"
        ):
            _emit(
                self.collector,
                "BUG002",
                self.path,
                node,
                self.symbol,
                "Bare or BaseException handler can hide process-control and unrelated errors.",
                "Handler catches every exception or BaseException.",
                "Catch only the expected exception types and allow interrupts to propagate.",
            )
        if broad and node.body and all(
            isinstance(statement, ast.Pass)
            or (
                isinstance(statement, ast.Return)
                and (statement.value is None or isinstance(statement.value, ast.Constant) and statement.value.value is None)
            )
            for statement in node.body
        ):
            _emit(
                self.collector,
                "BUG003",
                self.path,
                node,
                self.symbol,
                "Broad exception handler silently discards failures.",
                "Broad handler only passes or returns None.",
                "Handle expected exceptions explicitly and preserve diagnostic context.",
                confidence="Medium",
            )
        self.generic_visit(node)

    def visit_Dict(self, node: ast.Dict) -> None:
        seen: dict[tuple[object], ast.AST] = {}
        for key in node.keys:
            if key is None:
                continue
            literal = _literal_key(key)
            if literal is None:
                continue
            previous = seen.get(literal)
            if previous is not None:
                _emit(
                    self.collector,
                    "BUG004",
                    self.path,
                    key,
                    self.symbol,
                    "Dictionary literal repeats a statically known key; the later value replaces the earlier one.",
                    f"Repeated literal key at line {key.lineno}.",
                    "Remove the duplicate key or correct its spelling.",
                )
            else:
                seen[literal] = key
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:
        operands = [node.left, *node.comparators]
        for index, operation in enumerate(node.ops):
            if isinstance(operation, (ast.Is, ast.IsNot)):
                literals = [
                    operand for operand in operands[index:index + 2]
                    if isinstance(operand, ast.Constant)
                    and operand.value is not None
                    and operand.value is not Ellipsis
                    and not isinstance(operand.value, bool)
                ]
                if literals:
                    _emit(
                        self.collector,
                        "BUG007",
                        self.path,
                        literals[0],
                        self.symbol,
                        "Identity comparison with a non-singleton literal is likely unintended.",
                        "Uses 'is' or 'is not' with a literal value.",
                        "Use equality comparison for value semantics.",
                        severity="Low",
                        confidence="Medium",
                    )
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        scope = tuple(self.scope_ids)
        if (
            isinstance(node.func, ast.Attribute) and node.func.attr == "close"
            and isinstance(node.func.value, ast.Name)
        ):
            self.closed_names.setdefault(scope, {})[node.func.value.id] = node.lineno
        if isinstance(node.func, ast.Name) and node.func.id == "open":
            if id(node) not in self.with_context_calls and self.assigned_call_names.get(id(node)):
                self.open_handles.append((node, scope, self.symbol))
        self.generic_visit(node)

    def finish_handles(self) -> None:
        for node, scope, symbol in self.open_handles:
            closed = self.closed_names.get(scope, {})
            if not any(closed.get(name, 0) >= node.lineno for name in self.assigned_call_names[id(node)]):
                _emit(
                    self.collector, "BUG008", self.path, node, symbol,
                    "File opened outside a context manager has no statically visible close call.",
                    "Assigned open() result has no matching close() later in the same scope.",
                    "Use 'with open(...) as handle' so the file is closed reliably.",
                    severity="Medium", confidence="Low",
                )

    def finish_imports(self) -> None:
        if PurePosixPath(self.path).name == "__init__.py":
            return
        for binding, _, node, import_scope, scope_kind, future_annotations in self.imports:
            if future_annotations:
                continue
            if not import_scope and binding in self.exported_names:
                continue
            uses = self.load_scopes.get(binding, [])
            if any(
                use_scope == import_scope
                or (
                    scope_kind != "module"
                    and scope_kind != "class"
                    and use_scope[: len(import_scope)] == import_scope
                )
                or not import_scope
                for use_scope in uses
            ):
                continue
            _emit(
                self.collector,
                "BUG009",
                self.path,
                node,
                self.symbol,
                "Import binding has no statically visible use in this module.",
                f"Imported name '{binding}' is not referenced by a Name node.",
                "Remove the import or use it; dynamic and string-based access may not be visible statically.",
                severity="Low",
                confidence="Medium",
            )

    def generic_visit(self, node: ast.AST) -> None:
        self.budget.check()
        super().generic_visit(node)


def analyze_bugs(
    tree: ast.Module,
    path: str,
    collector: FindingCollector,
    budget: AnalysisBudget,
) -> None:
    visitor = _BugVisitor(tree, path, collector, budget)
    visitor.visit(tree)
    visitor.finish_handles()
    visitor.finish_imports()
    unreachable = _UnreachableVisitor(path, collector, budget)
    unreachable.visit(tree)
