"""Custom, non-executing AST security checks with conservative confidence."""

from __future__ import annotations

import ast
import math
import re
from collections import Counter
from typing import Iterable

from .models import AnalysisBudget, Finding, FindingCollector

_CREDENTIAL_NAME = re.compile(
    r"(?i)(password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)"
)
_SECURITY_CONTEXT = re.compile(r"(?i)(auth|password|passwd|token|secret|signature|credential|cert)")
_TOKEN_LITERAL = re.compile(
    r"^(?:gh[pousr]_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16}|sk-[A-Za-z0-9_-]{20,})$"
)
_PLACEHOLDERS = {
    "", "password", "changeme", "change-me", "example", "sample", "test",
    "placeholder", "your-token", "your_api_key", "none", "null", "***",
}
_SUBPROCESS_CALLS = {"run", "Popen", "call", "check_call", "check_output"}
_DESERIALIZERS = {
    "pickle.load", "pickle.loads", "marshal.load", "marshal.loads",
    "shelve.open", "yaml.unsafe_load",
}


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


def _entropy(value: str) -> float:
    if not value:
        return 0.0
    counts = Counter(value)
    return -sum((count / len(value)) * math.log2(count / len(value)) for count in counts.values())


def _target_names(target: ast.AST) -> Iterable[str]:
    if isinstance(target, ast.Name):
        yield target.id
    elif isinstance(target, ast.Attribute):
        yield target.attr
    elif isinstance(target, ast.arg):
        yield target.arg
    elif isinstance(target, (ast.Tuple, ast.List)):
        for item in target.elts:
            yield from _target_names(item)


def _emit(
    collector: FindingCollector,
    rule_id: str,
    path: str,
    node: ast.AST,
    symbol: str | None,
    explanation: str,
    evidence: str,
    remediation: str,
    severity: str,
    confidence: str,
    cwe: str | None,
) -> None:
    collector.add(
        Finding(
            rule_id=rule_id,
            category="security",
            severity=severity,  # type: ignore[arg-type]
            confidence=confidence,  # type: ignore[arg-type]
            file_path=path,
            start_line=getattr(node, "lineno", 1),
            end_line=getattr(node, "end_lineno", getattr(node, "lineno", 1)),
            related_symbol=symbol,
            explanation=explanation,
            evidence=evidence,
            remediation=remediation,
            cwe=cwe,
            detection_method="Python AST security rule",
            provenance=["quality.security_rules"],
        )
    )


class _SecurityVisitor(ast.NodeVisitor):
    def __init__(
        self,
        path: str,
        collector: FindingCollector,
        budget: AnalysisBudget,
    ) -> None:
        self.path = path
        self.collector = collector
        self.budget = budget
        self.scope: list[str] = []
        self.module_aliases: dict[str, str] = {}
        self.function_aliases: dict[str, str] = {}

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            root = alias.name.split(".", 1)[0]
            self.module_aliases[alias.asname or root] = alias.name if alias.asname else root

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name != "*":
                self.function_aliases[alias.asname or alias.name] = (
                    "." * node.level + (node.module or "") + "." + alias.name
                )

    @property
    def symbol(self) -> str | None:
        return ".".join(self.scope) or None

    def _canonical_callee(self, node: ast.AST) -> str:
        name = _dotted(node)
        if "." not in name and name in self.function_aliases:
            return self.function_aliases[name]
        parts = name.split(".")
        if parts and parts[0] in self.module_aliases:
            parts[0] = self.module_aliases[parts[0]]
        return ".".join(parts)

    def _credential_assignment(self, node: ast.AST, value: ast.AST) -> None:
        if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
            return
        secret = value.value.strip()
        if secret.lower() in _PLACEHOLDERS:
            return
        for name in _target_names(node):
            if not _CREDENTIAL_NAME.search(name):
                continue
            looks_like_token = bool(_TOKEN_LITERAL.fullmatch(secret))
            probable = len(secret) >= 8 and (
                looks_like_token or _entropy(secret) >= 2.8
            )
            if not probable:
                continue
            _emit(
                self.collector,
                "SEC101",
                self.path,
                value,
                self.symbol,
                "A credential-like string literal is assigned to a sensitive variable name.",
                f"Possible credential in '{name}' is [REDACTED].",
                "Load credentials from a secret manager or protected environment variable and rotate exposed values.",
                "High" if looks_like_token else "Medium",
                "High" if looks_like_token else "Medium",
                "CWE-798",
            )

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is not None:
            self._credential_assignment(node.target, node.value)
        self.generic_visit(node)

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self._credential_assignment(node.target, node.value)
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str) and _TOKEN_LITERAL.fullmatch(node.value.strip()):
            _emit(
                self.collector,
                "SEC101",
                self.path,
                node,
                self.symbol,
                "A credential-shaped token literal appears in source.",
                "Credential-shaped literal is redacted from this report.",
                "Remove the literal, rotate the credential, and load it from a protected secret source.",
                "High",
                "High",
                "CWE-798",
            )

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.scope.append(node.name)
        args = node.args
        positional = args.posonlyargs + args.args
        for arg, value in zip(reversed(positional), reversed(args.defaults)):
            self._credential_assignment(arg, value)
        for arg, value in zip(args.kwonlyargs, args.kw_defaults):
            if value is not None:
                self._credential_assignment(arg, value)
        modules, functions = self.module_aliases, self.function_aliases
        self.module_aliases, self.function_aliases = modules.copy(), functions.copy()
        self.generic_visit(node)
        self.module_aliases, self.function_aliases = modules, functions
        self.scope.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node: ast.Call) -> None:
        callee = self._canonical_callee(node.func)
        short_name = callee.rsplit(".", 1)[-1]
        if short_name in {"eval", "exec"} and (
            callee in {"eval", "exec", "builtins.eval", "builtins.exec"}
        ):
            _emit(
                self.collector, "SEC102", self.path, node, self.symbol,
                "Dynamic evaluation can execute attacker-controlled Python when inputs are untrusted.",
                f"Call to {short_name} detected; input origin is not inferred.",
                "Replace dynamic evaluation with explicit parsing or a constrained interpreter.",
                "High", "High", "CWE-95",
            )
        if callee in _DESERIALIZERS:
            _emit(
                self.collector, "SEC105", self.path, node, self.symbol,
                "Deserialization API may instantiate unsafe objects for untrusted input.",
                f"Call to {callee} detected; trust of the input is unknown.",
                "Use a safe data format and validate data before use; never deserialize untrusted pickle data.",
                "High", "Medium", "CWE-502",
            )
        if callee in {"yaml.load", "yaml.full_load"}:
            loader = next((keyword.value for keyword in node.keywords if keyword.arg == "Loader"), None)
            if loader is None and len(node.args) > 1:
                loader = node.args[1]
            safe_loader = loader is not None and self._canonical_callee(loader) in {
                "yaml.SafeLoader", "yaml.CSafeLoader", "yaml.BaseLoader", "yaml.CBaseLoader",
            }
            if not safe_loader:
                _emit(
                    self.collector, "SEC110", self.path, node, self.symbol,
                    "YAML loader may construct arbitrary Python objects.",
                    f"{callee} is called without a statically recognized safe loader.",
                    "Use yaml.safe_load or an explicitly safe loader for untrusted YAML.",
                    "High", "Medium", "CWE-502",
                )
        if short_name in _SUBPROCESS_CALLS and callee.startswith("subprocess."):
            shell = next((keyword.value for keyword in node.keywords if keyword.arg == "shell"), None)
            if isinstance(shell, ast.Constant) and shell.value is True:
                _emit(
                    self.collector, "SEC103", self.path, node, self.symbol,
                    "Subprocess uses shell=True, which can permit command injection when arguments contain untrusted data.",
                    "shell=True is explicitly enabled.",
                    "Pass an argument list with shell=False and validate individual arguments.",
                    "High", "High", "CWE-78",
                )
        if callee == "tempfile.mktemp":
            _emit(
                self.collector, "SEC107", self.path, node, self.symbol,
                "mktemp returns a path without atomically creating the file, creating a race window.",
                "Call to tempfile.mktemp detected.",
                "Use tempfile.NamedTemporaryFile or a securely created temporary directory.",
                "High", "High", "CWE-377",
            )
        if short_name in {"execute", "executemany"} and node.args:
            query = node.args[0]
            dynamic_query = (
                isinstance(query, ast.JoinedStr) and any(isinstance(v, ast.FormattedValue) for v in query.values)
                or isinstance(query, ast.BinOp) and not (
                    isinstance(query.op, ast.Add)
                    and isinstance(query.left, ast.Constant) and isinstance(query.right, ast.Constant)
                )
                or isinstance(query, ast.Call)
                and isinstance(query.func, ast.Attribute)
                and query.func.attr == "format"
            )
            if dynamic_query:
                _emit(
                    self.collector, "SEC104", self.path, node, self.symbol,
                    "SQL statement is assembled dynamically rather than through visible parameter binding.",
                    "First SQL argument uses interpolation, concatenation, or format().",
                    "Use parameterized SQL placeholders and pass values separately.",
                    "High", "Medium", "CWE-89",
                )
        if callee in {"hashlib.md5", "hashlib.sha1", "hashlib.new"}:
            used_for_security = next(
                (keyword.value for keyword in node.keywords if keyword.arg == "usedforsecurity"),
                None,
            )
            algorithm = callee.rsplit(".", 1)[-1]
            if algorithm == "new" and node.args and isinstance(node.args[0], ast.Constant):
                algorithm = str(node.args[0].value).lower()
            sensitive_context = bool(_SECURITY_CONTEXT.search(".".join(self.scope)))
            explicitly_security_sensitive = (
                isinstance(used_for_security, ast.Constant) and used_for_security.value is True
            )
            explicitly_nonsecurity = (
                isinstance(used_for_security, ast.Constant) and used_for_security.value is False
            )
            if algorithm in {"md5", "sha1"} and not explicitly_nonsecurity and (
                sensitive_context or explicitly_security_sensitive
            ):
                _emit(
                    self.collector, "SEC106", self.path, node, self.symbol,
                    f"Weak hash algorithm {algorithm.upper()} appears in a security-sensitive context.",
                    f"Use of {algorithm} in a security-related symbol; purpose requires review.",
                    "Use a modern cryptographic hash or a password-hashing scheme appropriate to the use case.",
                    "Medium", "Low", "CWE-327",
                )
        if short_name == "_create_unverified_context":
            _emit(
                self.collector, "SEC108", self.path, node, self.symbol,
                "TLS context disables certificate verification.",
                "Call to an unverified SSL context factory detected.",
                "Use the default verified TLS context and configure trusted certificates.",
                "High", "High", "CWE-295",
            )
        for keyword in node.keywords:
            if (
                keyword.arg == "verify"
                and isinstance(keyword.value, ast.Constant) and keyword.value.value is False
                and (callee.startswith(("requests.", "httpx."))
                     or short_name in {"get", "post", "put", "patch", "delete", "request", "head", "options"})
            ):
                _emit(
                    self.collector, "SEC108", self.path, node, self.symbol,
                    "TLS certificate verification is disabled for this request.",
                    "verify=False is explicitly configured.",
                    "Enable certificate verification and configure a trusted CA bundle if needed.",
                    "High", "High", "CWE-295",
                )
        if short_name in {"open", "Path", "send_file", "send_from_directory"} and node.args:
            path_argument = node.args[0]
            traversal_constant = (
                isinstance(path_argument, ast.Constant)
                and isinstance(path_argument.value, str)
                and ("../" in path_argument.value or "..\\" in path_argument.value)
            )
            untrusted_name = (
                isinstance(path_argument, ast.Name)
                and bool(re.search(r"(?i)(user|request|filename|file_path|filepath)", path_argument.id))
            )
            if traversal_constant or untrusted_name:
                _emit(
                    self.collector, "SEC109", self.path, node, self.symbol,
                    "Path argument contains a traversal marker or appears externally supplied; containment is not proven.",
                    "A path traversal candidate was detected; input origin is not inferred.",
                    "Resolve paths against an allowed root, reject escapes after normalization, and avoid using untrusted path fragments directly.",
                    "Medium", "Low", "CWE-22",
                )
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            self._credential_assignment(target, node.value)
            if (
                isinstance(target, ast.Attribute)
                and target.attr == "check_hostname"
                and isinstance(node.value, ast.Constant)
                and node.value.value is False
            ):
                _emit(
                    self.collector, "SEC108", self.path, node, self.symbol,
                    "TLS hostname verification is disabled.",
                    "check_hostname is assigned False.",
                    "Keep hostname verification enabled and validate certificate configuration.",
                    "High", "High", "CWE-295",
                )
            if (
                isinstance(target, ast.Attribute)
                and target.attr == "verify_mode"
                and isinstance(node.value, ast.Attribute)
                and node.value.attr == "CERT_NONE"
            ):
                _emit(
                    self.collector, "SEC108", self.path, node, self.symbol,
                    "TLS certificate verification is disabled.",
                    "verify_mode is assigned CERT_NONE.",
                    "Use ssl.CERT_REQUIRED and configure trusted certificates.",
                    "High", "High", "CWE-295",
                )
        self.generic_visit(node)

    def generic_visit(self, node: ast.AST) -> None:
        self.budget.check()
        super().generic_visit(node)


def analyze_security(
    tree: ast.Module,
    path: str,
    collector: FindingCollector,
    budget: AnalysisBudget,
) -> None:
    _SecurityVisitor(path, collector, budget).visit(tree)
