"""Conservative repository-wide import, call, and inheritance resolution."""

from __future__ import annotations

import builtins
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .builder import _GraphBuilder

from .identifiers import qualified_name as qualify, stable_graph_id

_BUILTIN_NAMES = frozenset(dir(builtins))


class SymbolResolver:
    """Resolve static references against graph nodes created by the builder."""

    def __init__(self, builder: _GraphBuilder) -> None:
        self.builder = builder
        self.repository = builder.repository
        self.files = builder.files
        self.limits = builder.limits
        self.graph = builder.graph
        self.modules = builder.modules
        self.packages = builder.packages
        self.symbols = builder.symbols
        self.module_for_path = builder.module_for_path
        self.bindings = builder.bindings

    def resolve(self) -> None:
        self._resolve_imports()
        self._resolve_inheritance()
        self._resolve_calls()

    def _relative_module(
        self,
        module_name: str,
        path: str,
        level: int,
        imported: str | None,
    ) -> str | None:
        if PurePosixPath(path).name == "__init__.py":
            package_parts = module_name.split(".") if module_name else []
        else:
            package_parts = module_name.rpartition(".")[0].split(".") if "." in module_name else []
        if level > len(package_parts):
            return None
        keep = len(package_parts) - level + 1
        base_parts = package_parts[:keep]
        if imported:
            base_parts.extend(imported.split("."))
        return ".".join(base_parts)

    def _module_target(self, name: str) -> tuple[str | None, list[str]]:
        module_ids = sorted(
            node_id for node_id in self.modules.get(name, []) if node_id in self.graph
        )
        package_ids = sorted(
            node_id for node_id in self.packages.get(name, []) if node_id in self.graph
        )
        if self._module_was_omitted(name):
            return None, sorted(set(module_ids + package_ids))
        if module_ids and package_ids:
            module_paths = {
                self.graph.nodes[node_id].get("path")
                for node_id in module_ids
                if node_id in self.graph
            }
            package_init_modules = {
                module_path
                for module_path in module_paths
                if module_path and PurePosixPath(module_path).name == "__init__.py"
            }
            if len(module_ids) == 1 and len(package_ids) == 1 and package_init_modules:
                return module_ids[0], [module_ids[0]]
            candidates = sorted([*module_ids, *package_ids])
        else:
            candidates = module_ids or package_ids
        return (candidates[0] if len(candidates) == 1 else None, candidates)

    def _module_was_omitted(self, name: str) -> bool:
        return name in self.builder.omitted_modules or name in self.builder.omitted_packages

    def _symbol_targets(self, name: str) -> list[str]:
        """Return only definitions that survived graph node limits."""
        return sorted(
            node_id
            for node_id in self.symbols.get(name, [])
            if node_id in self.graph
        )

    def _symbol_was_omitted(self, name: str) -> bool:
        return name in self.builder.omitted_symbols

    def _external_node(self, dependency_name: str) -> str | None:
        top_level = dependency_name.split(".", 1)[0] or dependency_name
        node_id = stable_graph_id(self.repository, "External dependency", None, top_level)
        if not self.builder.add_node(
            node_id,
            top_level,
            "External dependency",
            None,
            dependency=top_level,
        ):
            return None
        return node_id

    def _unresolved(
        self,
        source_id: str,
        name: str,
        kind: str,
        status: str,
        evidence: str,
        strategy: str,
        path: str,
        line: int | None,
        candidates: list[str] | None = None,
    ) -> None:
        self.builder.add_diagnostic(
            source_id,
            name,
            kind,
            status,
            evidence,
            strategy,
            path,
            line,
            candidates,
        )

    def _resolve_imports(self) -> None:
        for item in self.files:
            self.builder.check_deadline()
            if item.get("status") != "success":
                continue
            path = item.get("path", "")
            module_name = self.module_for_path.get(path, "")
            source_id = self.builder.module_id_by_path.get(path)
            if source_id is None:
                continue
            for statement in item.get("imports", []):
                self.builder.check_deadline()
                if self.builder.edge_count >= self.limits.max_edges:
                    self.builder.truncation_reasons.add("max_graph_edges")
                    return
                scope = statement.get("enclosing_scope") or ""
                current_bindings = self.bindings.setdefault((path, scope), {})
                kind = statement.get("kind")
                line = statement.get("line")
                if kind == "import":
                    for imported in statement.get("names", []):
                        name = imported.get("name", "")
                        alias = imported.get("alias")
                        target, candidates = self._module_target(name)
                        if target is not None:
                            self.builder.add_edge(
                                source_id,
                                target,
                                "IMPORTS",
                                resolution_status="resolved",
                                evidence=f"import {name}",
                                strategy="exact module/package name",
                                line=line,
                            )
                            self.builder.add_edge(
                                source_id,
                                target,
                                "DEPENDS_ON",
                                resolution_status="resolved",
                                evidence=f"import {name}",
                                strategy="exact module/package name",
                                line=line,
                            )
                            current_bindings[alias or name.split(".", 1)[0]] = (
                                target,
                                "module",
                                name if alias else name.split(".", 1)[0],
                            )
                            self._unresolved(
                                source_id,
                                name,
                                "import",
                                "resolved",
                                f"import {name}",
                                "exact module/package name",
                                path,
                                line,
                                [target],
                            )
                        elif len(candidates) > 1 or self._module_was_omitted(name):
                            status = "ambiguous" if candidates else "unresolved"
                            self._unresolved(
                                source_id,
                                name,
                                "import",
                                status,
                                f"import {name}",
                                "duplicate or limit-omitted module/package candidate",
                                path,
                                line,
                                candidates,
                            )
                        else:
                            dependency = self._external_node(name)
                            if dependency is None:
                                self._unresolved(
                                    source_id,
                                    name,
                                    "import",
                                    "unresolved",
                                    f"import {name}",
                                    "external dependency node omitted by max_graph_nodes",
                                    path,
                                    line,
                                )
                                continue
                            self.builder.add_edge(
                                source_id,
                                dependency,
                                "IMPORTS",
                                resolution_status="external",
                                evidence=f"import {name}",
                                strategy="external top-level package candidate",
                                line=line,
                            )
                            self.builder.add_edge(
                                source_id,
                                dependency,
                                "DEPENDS_ON",
                                resolution_status="external",
                                evidence=f"import {name}",
                                strategy="external top-level package candidate",
                                line=line,
                            )
                            current_bindings[alias or name.split(".", 1)[0]] = (
                                dependency,
                                "external",
                                name if alias else name.split(".", 1)[0],
                            )
                            self._unresolved(
                                source_id,
                                name,
                                "import",
                                "external",
                                f"import {name}",
                                "external top-level package candidate",
                                path,
                                line,
                            )
                elif kind == "from":
                    imported_module = statement.get("module")
                    level = int(statement.get("level", 0))
                    base_name = (
                        self._relative_module(module_name, path, level, imported_module)
                        if level
                        else imported_module or ""
                    )
                    if base_name is None:
                        self._unresolved(
                            source_id,
                            imported_module or ".",
                            "import",
                            "unresolved",
                            f"relative import level {level} escapes package {module_name}",
                            "relative module path validation",
                            path,
                            line,
                        )
                        continue
                    base_target, base_candidates = self._module_target(base_name)
                    relative = level > 0
                    if base_target is None and (
                        len(base_candidates) > 1 or self._module_was_omitted(base_name)
                    ):
                        self._unresolved(
                            source_id,
                            base_name,
                            "import",
                            "ambiguous" if base_candidates else "unresolved",
                            f"from {base_name} import ...",
                            "duplicate or limit-omitted module/package candidate",
                            path,
                            line,
                            base_candidates,
                        )
                        continue
                    if base_target is None and relative:
                        self._unresolved(
                            source_id,
                            base_name,
                            "import",
                            "unresolved",
                            f"relative import from {base_name}",
                            "relative module path lookup",
                            path,
                            line,
                        )
                        continue
                    if base_target is None:
                        dependency_name = base_name or (statement.get("names") or [{}])[0].get("name", "")
                        dependency = self._external_node(dependency_name)
                        if dependency is None:
                            self._unresolved(
                                source_id,
                                dependency_name,
                                "import",
                                "unresolved",
                                f"from {dependency_name} import ...",
                                "external dependency node omitted by max_graph_nodes",
                                path,
                                line,
                            )
                            continue
                        self.builder.add_edge(
                            source_id,
                            dependency,
                            "IMPORTS",
                            resolution_status="external",
                            evidence=f"from {dependency_name} import ...",
                            strategy="external top-level package candidate",
                            line=line,
                        )
                        self.builder.add_edge(
                            source_id,
                            dependency,
                            "DEPENDS_ON",
                            resolution_status="external",
                            evidence=f"from {dependency_name} import ...",
                            strategy="external top-level package candidate",
                            line=line,
                        )
                        for imported in statement.get("names", []):
                            local_name = imported.get("alias") or imported.get("name", "")
                            current_bindings[local_name] = (dependency, "external", local_name)
                        self._unresolved(
                            source_id,
                            dependency_name,
                            "import",
                            "external",
                            f"from {dependency_name} import ...",
                            "external top-level package candidate",
                            path,
                            line,
                        )
                        continue

                    if source_id != base_target:
                        self.builder.add_edge(
                            source_id,
                            base_target,
                            "IMPORTS",
                            resolution_status="resolved",
                            evidence=f"from {base_name} import ...",
                            strategy="exact module/package name",
                            line=line,
                        )
                        self.builder.add_edge(
                            source_id,
                            base_target,
                            "DEPENDS_ON",
                            resolution_status="resolved",
                            evidence=f"from {base_name} import ...",
                            strategy="exact module/package name",
                            line=line,
                        )
                    self._unresolved(
                        source_id,
                        base_name,
                        "import",
                        "resolved",
                        f"from {base_name} import ...",
                        "exact module/package name",
                        path,
                        line,
                        [base_target],
                    )
                    for imported in statement.get("names", []):
                        name = imported.get("name", "")
                        alias = imported.get("alias") or name
                        imported_name = qualify(base_name, name)
                        _, module_candidates = self._module_target(imported_name)
                        symbol_candidates = self._symbol_targets(imported_name)
                        target_candidates = module_candidates or symbol_candidates
                        omitted_target = (
                            self._module_was_omitted(imported_name)
                            or self._symbol_was_omitted(imported_name)
                        )
                        if omitted_target:
                            self._unresolved(
                                source_id,
                                name,
                                "imported_symbol",
                                "ambiguous" if target_candidates else "unresolved",
                                f"from {base_name} import {name}",
                                "candidate omitted by max_graph_nodes",
                                path,
                                line,
                                target_candidates,
                            )
                            continue
                        if len(target_candidates) == 1:
                            target = target_candidates[0]
                            target_kind = "module" if module_candidates else "symbol"
                            current_bindings[alias] = (target, target_kind, imported_name)
                            if target_kind == "module":
                                self.builder.add_edge(
                                    source_id,
                                    target,
                                    "IMPORTS",
                                    resolution_status="resolved",
                                    evidence=f"from {base_name} import {name}",
                                    strategy="qualified module index",
                                    line=line,
                                )
                                self.builder.add_edge(
                                    source_id,
                                    target,
                                    "DEPENDS_ON",
                                    resolution_status="resolved",
                                    evidence=f"from {base_name} import {name}",
                                    strategy="qualified module index",
                                    line=line,
                                )
                            else:
                                self.builder.add_edge(
                                    source_id,
                                    target,
                                    "REFERENCES",
                                    resolution_status="resolved",
                                    evidence=f"from {base_name} import {name}",
                                    strategy="qualified symbol index",
                                    line=line,
                                )
                            self._unresolved(
                                source_id,
                                name,
                                "imported_symbol",
                                "resolved",
                                f"from {base_name} import {name}",
                                "qualified module/symbol index",
                                path,
                                line,
                                [target],
                            )
                        elif len(target_candidates) > 1:
                            self._unresolved(
                                source_id,
                                name,
                                "imported_symbol",
                                "ambiguous",
                                f"from {base_name} import {name}",
                                "duplicate qualified name",
                                path,
                                line,
                                target_candidates,
                            )
                        elif name == "*":
                            self._unresolved(
                                source_id,
                                name,
                                "imported_symbol",
                                "unresolved",
                                f"from {base_name} import *",
                                "wildcard exports are not inferred",
                                path,
                                line,
                            )
                        else:
                            self._unresolved(
                                source_id,
                                name,
                                "imported_symbol",
                                "unresolved",
                                f"from {base_name} import {name}",
                                "qualified module/symbol lookup",
                                path,
                                line,
                            )
                            current_bindings[alias] = (None, "unresolved", name)

    def _resolve_name(
        self,
        name: str,
        module_name: str,
        scope: str | None,
        path: str,
    ) -> tuple[str | None, str, list[str], str]:
        scope_parts = scope.split(".") if scope else []
        bindings = {}
        class_scope = ""
        root = name.split(".", 1)[0]
        for end in range(len(scope_parts), 0, -1):
            prefix = ".".join(scope_parts[:end])
            if any(
                self.graph.nodes[n]["node_type"] == "Class"
                for n in self.symbols.get(qualify(module_name, prefix), ())
            ):
                class_scope = class_scope or prefix
                if end < len(scope_parts):
                    continue
            local = self.bindings.get((path, prefix), {})
            if root in local:
                bindings = local
                break
            candidate_name = qualify(
                module_name,
                ".".join([*scope_parts[:end], name]),
            )
            candidates = self._symbol_targets(candidate_name)
            if self._symbol_was_omitted(candidate_name):
                return (
                    None,
                    "ambiguous" if candidates else "unresolved",
                    candidates,
                    "candidate definition omitted by max_graph_nodes",
                )
            if len(candidates) == 1:
                return candidates[0], "resolved", candidates, "lexical qualified-name lookup"
            if len(candidates) > 1:
                return None, "ambiguous", candidates, "duplicate lexical qualified name"

        if not bindings:
            bindings = self.bindings.get((path, ""), {})
        if "." in name and root in bindings:
            first, suffix = name.split(".", 1)
            bound_id, bound_kind, bound_name = bindings[first]
            if bound_id is None or bound_id not in self.graph:
                return None, "unresolved", [], "import target omitted by graph node limit"
            if bound_kind == "external":
                return bound_id, "external", [bound_id], "import alias to external dependency candidate"
            if bound_kind in {"module", "symbol"}:
                target_name = qualify(bound_name, suffix)
                candidates = [
                    node_id
                    for node_id in self.modules.get(target_name, [])
                    if node_id in self.graph
                ] or self._symbol_targets(target_name)
                if self._module_was_omitted(target_name) or self._symbol_was_omitted(target_name):
                    return (
                        None,
                        "ambiguous" if candidates else "unresolved",
                        candidates,
                        "qualified import candidate omitted by max_graph_nodes",
                    )
                if len(candidates) == 1:
                    return candidates[0], "resolved", candidates, "import alias and qualified symbol index"
                if len(candidates) > 1:
                    return None, "ambiguous", candidates, "duplicate qualified import target"

        if name in bindings:
            bound_id, bound_kind, _ = bindings[name]
            if bound_kind == "unresolved":
                return None, "unresolved", [], "imported symbol could not be resolved"
            if bound_id is None or bound_id not in self.graph:
                return None, "unresolved", [], "import target omitted by graph node limit"
            return bound_id, "external" if bound_kind == "external" else "resolved", [bound_id], "import binding"

        if "." in name:
            if name.startswith(("self.", "cls.")) and class_scope:
                target = qualify(module_name, f"{class_scope}.{name.split('.', 1)[1]}")
                candidates = self._symbol_targets(target)
                if self._symbol_was_omitted(target):
                    return (
                        None,
                        "ambiguous" if candidates else "unresolved",
                        candidates,
                        "class method omitted by max_graph_nodes",
                    )
                if len(candidates) == 1:
                    return candidates[0], "resolved", candidates, "enclosing class method lookup"
                if len(candidates) > 1:
                    return None, "ambiguous", candidates, "duplicate class method"
            target_name = qualify(module_name, name)
            candidates = self._symbol_targets(target_name)
            if self._symbol_was_omitted(target_name):
                return (
                    None,
                    "ambiguous" if candidates else "unresolved",
                    candidates,
                    "qualified definition omitted by max_graph_nodes",
                )
            if len(candidates) == 1:
                return candidates[0], "resolved", candidates, "module-qualified symbol lookup"
            if len(candidates) > 1:
                return None, "ambiguous", candidates, "duplicate module-qualified symbol"

        candidates = self._symbol_targets(qualify(module_name, name))
        local_name = qualify(module_name, name)
        if self._symbol_was_omitted(local_name):
            return (
                None,
                "ambiguous" if candidates else "unresolved",
                candidates,
                "local definition omitted by max_graph_nodes",
            )
        if len(candidates) == 1:
            return candidates[0], "resolved", candidates, "module-local symbol lookup"
        if len(candidates) > 1:
            return None, "ambiguous", candidates, "duplicate module-local symbol"
        if name in _BUILTIN_NAMES and "." not in name:
            dependency = self._external_node("builtins")
            if dependency is None:
                return None, "unresolved", [], "built-in dependency node omitted by max_graph_nodes"
            return dependency, "external", [dependency], "Python built-in name"
        return None, "unresolved", [], "static symbol index lookup"

    def _source_for_scope(self, path: str, scope: str | None, line: int) -> str | None:
        if not scope:
            return self.builder.module_id_by_path.get(path)
        name = qualify(self.module_for_path[path], scope)
        for node_id in self._symbol_targets(name):
            node = self.graph.nodes[node_id]
            metadata = node["metadata"]
            if node["path"] == path and metadata["line"] <= line <= metadata["end_line"]:
                return node_id
        return None

    def _resolve_inheritance(self) -> None:
        for item in self.files:
            self.builder.check_deadline()
            if item.get("status") != "success":
                continue
            path = item.get("path", "")
            module_name = self.module_for_path.get(path, "")
            for class_data in item.get("classes", []):
                source_id = self._source_for_scope(
                    path, class_data.get("qualified_name"), class_data.get("line", 0)
                )
                if source_id is None:
                    continue
                for base in class_data.get("bases", []):
                    self.builder.check_deadline()
                    if self.builder.edge_count >= self.limits.max_edges:
                        self.builder.truncation_reasons.add("max_graph_edges")
                        return
                    target, status, candidates, strategy = self._resolve_name(
                        base,
                        module_name,
                        class_data.get("qualified_name", "").rpartition(".")[0],
                        path,
                    )
                    if status == "resolved" and target:
                        target_type = self.graph.nodes[target].get("node_type")
                        if target_type in {"Class", "External dependency"}:
                            self.builder.add_edge(
                                source_id,
                                target,
                                "INHERITS",
                                resolution_status="resolved",
                                evidence=base,
                                strategy=strategy,
                                line=class_data.get("line"),
                            )
                            self._unresolved(
                                source_id,
                                base,
                                "inheritance",
                                "resolved",
                                base,
                                strategy,
                                path,
                                class_data.get("line"),
                                candidates,
                            )
                        else:
                            self._unresolved(
                                source_id,
                                base,
                                "inheritance",
                                "unresolved",
                                base,
                                "base did not resolve to a class",
                                path,
                                class_data.get("line"),
                            )
                    elif status == "external" and target:
                        self.builder.add_edge(
                            source_id,
                            target,
                            "REFERENCES",
                            resolution_status="external",
                            evidence=base,
                            strategy=strategy,
                            line=class_data.get("line"),
                        )
                        self._unresolved(
                            source_id,
                            base,
                            "inheritance",
                            "external",
                            base,
                            strategy,
                            path,
                            class_data.get("line"),
                            candidates,
                        )
                    else:
                        self._unresolved(
                            source_id,
                            base,
                            "inheritance",
                            status,
                            base,
                            strategy,
                            path,
                            class_data.get("line"),
                            candidates,
                        )

    def _resolve_calls(self) -> None:
        for item in self.files:
            self.builder.check_deadline()
            if item.get("status") != "success":
                continue
            path = item.get("path", "")
            module_name = self.module_for_path.get(path, "")
            for call in item.get("calls", []):
                self.builder.check_deadline()
                if self.builder.edge_count >= self.limits.max_edges:
                    self.builder.truncation_reasons.add("max_graph_edges")
                    return
                name = call.get("name", "")
                scope = call.get("enclosing_scope")
                source_id = self._source_for_scope(path, scope, call.get("line", 0))
                if source_id is None:
                    module_id = self.builder.module_id_by_path.get(path)
                    if module_id is not None:
                        self._unresolved(
                            module_id, name, "call", "unresolved", name,
                            "enclosing scope omitted by graph node limit", path, call.get("line"),
                        )
                    continue
                target, status, candidates, strategy = self._resolve_name(
                    name,
                    module_name,
                    scope,
                    path,
                )
                if status in {"resolved", "external"} and target:
                    self.builder.add_edge(
                        source_id,
                        target,
                        "CALLS",
                        resolution_status=status,
                        evidence=name,
                        strategy=strategy,
                        line=call.get("line"),
                    )
                self._unresolved(
                    source_id,
                    name,
                    "call",
                    status,
                    name,
                    strategy,
                    path,
                    call.get("line"),
                    candidates,
                )
