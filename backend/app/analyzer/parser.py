"""Static analysis of Python source using the standard-library AST module."""

import ast
import io
import tokenize
from typing import Any


def _expression_name(node: ast.AST) -> str:
    """Return a readable dotted name for a callable expression."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_expression_name(node.value)}.{node.attr}"
    if isinstance(node, ast.Call):
        return f"{_expression_name(node.func)}()"
    if isinstance(node, ast.Subscript):
        return f"{_expression_name(node.value)}[...]"
    return "<expression>"


def _annotation_name(node: ast.expr | None) -> str | None:
    return ast.unparse(node) if node is not None else None


def _parameters(arguments: ast.arguments) -> list[dict[str, Any]]:
    positional = arguments.posonlyargs + arguments.args
    defaults: list[ast.expr | None] = [
        None
    ] * (len(positional) - len(arguments.defaults)) + list(arguments.defaults)
    result: list[dict[str, Any]] = []

    for index, (argument, default) in enumerate(zip(positional, defaults)):
        if index < len(arguments.posonlyargs):
            kind = "positional_only"
        else:
            kind = "positional_or_keyword"
        result.append(
            {
                "name": argument.arg,
                "kind": kind,
                "annotation": _annotation_name(argument.annotation),
                "default": ast.unparse(default) if default is not None else None,
            }
        )

    if arguments.vararg is not None:
        result.append(
            {
                "name": arguments.vararg.arg,
                "kind": "var_positional",
                "annotation": _annotation_name(arguments.vararg.annotation),
                "default": None,
            }
        )

    for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults):
        result.append(
            {
                "name": argument.arg,
                "kind": "keyword_only",
                "annotation": _annotation_name(argument.annotation),
                "default": ast.unparse(default) if default is not None else None,
            }
        )

    if arguments.kwarg is not None:
        result.append(
            {
                "name": arguments.kwarg.arg,
                "kind": "var_keyword",
                "annotation": _annotation_name(arguments.kwarg.annotation),
                "default": None,
            }
        )
    return result


class _SourceVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.functions: list[dict[str, Any]] = []
        self.classes: list[dict[str, Any]] = []
        self.imports: list[dict[str, Any]] = []
        self.calls: list[dict[str, Any]] = []
        self._scope: list[tuple[str, str]] = []

    def _qualified_name(self, name: str) -> str:
        return ".".join([*(scope_name for scope_name, _ in self._scope), name])

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        is_method = bool(self._scope and self._scope[-1][1] == "class")
        kind = "method" if is_method else "function"
        qualified_name = self._qualified_name(node.name)
        parameters = _parameters(node.args)
        self.functions.append(
            {
                "name": node.name,
                "qualified_name": qualified_name,
                "kind": kind,
                "is_async": isinstance(node, ast.AsyncFunctionDef),
                "parameters": parameters,
                "docstring": ast.get_docstring(node),
                "line": node.lineno,
                "end_line": node.end_lineno,
            }
        )
        self._visit_definition(node, "function")

    def _visit_definition(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, kind: str
    ) -> None:
        # Signatures, decorators and bases are evaluated in the enclosing scope.
        for field, value in ast.iter_fields(node):
            if field == "body":
                self._scope.append((node.name, kind))
                for statement in value:
                    self.visit(statement)
                self._scope.pop()
            elif isinstance(value, ast.AST):
                self.visit(value)
            elif isinstance(value, list):
                for child in value:
                    if isinstance(child, ast.AST):
                        self.visit(child)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        qualified_name = self._qualified_name(node.name)
        self.classes.append(
            {
                "name": node.name,
                "qualified_name": qualified_name,
                "docstring": ast.get_docstring(node),
                "line": node.lineno,
                "end_line": node.end_lineno,
                "bases": [_expression_name(base) for base in node.bases],
            }
        )
        self._visit_definition(node, "class")

    def visit_Import(self, node: ast.Import) -> None:
        scope = ".".join(name for name, _ in self._scope)
        self.imports.append(
            {
                **({"enclosing_scope": scope} if scope else {}),
                "kind": "import",
                "module": None,
                "level": 0,
                "names": [
                    {"name": alias.name, "alias": alias.asname}
                    for alias in node.names
                ],
                "line": node.lineno,
            }
        )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        scope = ".".join(name for name, _ in self._scope)
        self.imports.append(
            {
                **({"enclosing_scope": scope} if scope else {}),
                "kind": "from",
                "module": node.module,
                "level": node.level,
                "names": [
                    {"name": alias.name, "alias": alias.asname}
                    for alias in node.names
                ],
                "line": node.lineno,
            }
        )

    def visit_Call(self, node: ast.Call) -> None:
        self.calls.append(
            {
                "name": _expression_name(node.func),
                "enclosing_scope": (
                    ".".join(name for name, _ in self._scope) or None
                ),
                "line": node.lineno,
            }
        )
        self.generic_visit(node)


def _line_statistics(source_code: str) -> dict[str, int]:
    source_code = source_code.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = io.StringIO(source_code).readlines()
    blank_lines = sum(not line.strip() for line in lines)
    comment_only_lines: set[int] = set()

    for token in tokenize.generate_tokens(io.StringIO(source_code).readline):
        if token.type == tokenize.COMMENT:
            line = lines[token.start[0] - 1]
            if not line[: token.start[1]].strip():
                comment_only_lines.add(token.start[0])

    return {
        "total_lines": len(lines),
        "blank_lines": blank_lines,
        "comment_lines": len(comment_only_lines),
        "code_lines": len(lines) - blank_lines - len(comment_only_lines),
    }


def analyze_source(source_code: str, filename: str = "<string>") -> dict[str, Any]:
    """Parse Python source and return structural details without executing it."""
    tree = ast.parse(
        source_code.removeprefix("\ufeff"),
        filename=filename,
        type_comments=True,
    )
    return analyze_parsed_source(source_code, filename, tree)


def analyze_parsed_source(
    source_code: str,
    filename: str,
    tree: ast.Module,
) -> dict[str, Any]:
    """Analyze an already parsed tree so related static analyzers can reuse it."""
    visitor = _SourceVisitor()
    visitor.visit(tree)

    parameters_count = sum(
        len(function["parameters"]) for function in visitor.functions
    )
    function_count = sum(
        function["kind"] == "function" for function in visitor.functions
    )
    method_count = sum(
        function["kind"] == "method" for function in visitor.functions
    )

    return {
        "filename": filename,
        "functions": visitor.functions,
        "classes": visitor.classes,
        "imports": visitor.imports,
        "calls": visitor.calls,
        "statistics": {
            **_line_statistics(source_code),
            "functions": function_count,
            "methods": method_count,
            "classes": len(visitor.classes),
            "import_statements": len(visitor.imports),
            "calls": len(visitor.calls),
            "parameters": parameters_count,
        },
    }
