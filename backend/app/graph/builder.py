"""Build a deterministic, bounded static knowledge graph from AST results."""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

import networkx as nx

from .identifiers import qualified_name as qualify, stable_graph_id
from .resolver import SymbolResolver
from .errors import GraphAnalysisTimeoutError

logger = logging.getLogger(__name__)

Graph = nx.MultiDiGraph


@dataclass(frozen=True)
class GraphBuildLimits:
    max_nodes: int = 10_000
    max_edges: int = 25_000
    max_algorithm_nodes: int = 3_000
    betweenness_sample_size: int = 100
    max_diagnostics: int = 1_000
    timeout_seconds: int = 120


def _module_name(path: str) -> str:
    source_path = PurePosixPath(path)
    if source_path.name == "__init__.py":
        return ".".join(source_path.parent.parts)
    return ".".join(source_path.with_suffix("").parts)


class _GraphBuilder:
    def __init__(
        self,
        repository: dict[str, Any],
        files: list[dict[str, Any]],
        limits: GraphBuildLimits,
    ) -> None:
        self.repository = repository
        self.files = sorted(files, key=lambda item: item.get("path", ""))
        self.limits = limits
        self.deadline = time.monotonic() + limits.timeout_seconds
        self.work_since_deadline_check = 0
        self.graph: Graph = nx.MultiDiGraph()
        self.edge_count = 0
        self.truncation_reasons: set[str] = set()
        self.diagnostics_truncated = False
        self.diagnostics: list[dict[str, Any]] = []
        self.diagnostic_counts = {"resolved": 0, "ambiguous": 0, "unresolved": 0, "external": 0}
        self.modules: dict[str, list[str]] = {}
        self.packages: dict[str, list[str]] = {}
        self.symbols: dict[str, list[str]] = {}
        self.omitted_modules: set[str] = set()
        self.omitted_packages: set[str] = set()
        self.omitted_symbols: set[str] = set()
        self.module_id_by_path: dict[str, str] = {}
        self.module_for_path: dict[str, str] = {}
        self.bindings: dict[tuple[str, str], dict[str, tuple[str | None, str, str]]] = {}
        self.edge_ordinals: dict[tuple[str, str, str], int] = {}
        self.repository_id = stable_graph_id(
            repository,
            "Repository",
            None,
            repository.get("name", "repository"),
        )

    def add_node(
        self,
        node_id: str,
        qualified_name: str,
        node_type: str,
        path: str | None = None,
        **metadata: Any,
    ) -> bool:
        self.check_deadline()
        if node_id in self.graph:
            return True
        if self.graph.number_of_nodes() >= self.limits.max_nodes:
            self.truncation_reasons.add("max_graph_nodes")
            return False
        self.graph.add_node(
            node_id,
            qualified_name=qualified_name,
            node_type=node_type,
            path=path,
            metadata=metadata,
        )
        return True

    def add_edge(
        self,
        source: str,
        target: str,
        relationship: str,
        **attributes: Any,
    ) -> bool:
        self.check_deadline()
        if source not in self.graph or target not in self.graph:
            return False
        if self.edge_count >= self.limits.max_edges:
            self.truncation_reasons.add("max_graph_edges")
            return False
        ordinal_key = (source, target, relationship)
        ordinal = self.edge_ordinals.get(ordinal_key, 0)
        self.edge_ordinals[ordinal_key] = ordinal + 1
        edge_payload = "\0".join(
            [source, target, relationship, str(attributes.get("evidence", "")), str(attributes.get("line", "")), str(ordinal)]
        )
        edge_id = hashlib.sha256(edge_payload.encode("utf-8")).hexdigest()[:24]
        self.graph.add_edge(
            source,
            target,
            key=edge_id,
            id=edge_id,
            relationship=relationship,
            **attributes,
        )
        self.edge_count += 1
        return True

    def check_deadline(self, force: bool = False) -> None:
        """Check the graph-build deadline periodically without per-node clock cost."""
        self.work_since_deadline_check += 1
        if force or self.work_since_deadline_check >= 256:
            self.work_since_deadline_check = 0
            if time.monotonic() >= self.deadline:
                raise GraphAnalysisTimeoutError("Graph construction exceeded its time limit")

    def add_diagnostic(
        self,
        source_id: str,
        name: str,
        reference_kind: str,
        status: str,
        evidence: str,
        strategy: str,
        path: str | None,
        line: int | None,
        candidates: list[str] | None = None,
    ) -> str | None:
        self.diagnostic_counts[status] = self.diagnostic_counts.get(status, 0) + 1
        if status in {"ambiguous", "unresolved"}:
            unresolved_id = stable_graph_id(
                self.repository,
                "UnresolvedSymbol",
                path,
                f"{reference_kind}:{name}:{line}:{status}",
            )
            node_added = self.add_node(
                unresolved_id,
                name,
                "Unresolved symbol",
                path,
                resolution_status=status,
                evidence=evidence,
                strategy=strategy,
                candidate_node_ids=sorted(candidates or []),
            )
            self.add_edge(
                source_id,
                unresolved_id,
                "REFERENCES",
                resolution_status=status,
                evidence=evidence,
                strategy=strategy,
                line=line,
            )
            if not node_added:
                unresolved_id = None
        diagnostic = {
            "source_node_id": source_id,
            "name": name,
            "reference_kind": reference_kind,
            "resolution_status": status,
            "evidence": evidence,
            "resolution_strategy": strategy,
            "path": path,
            "line": line,
            "candidate_node_ids": sorted(
                node_id for node_id in (candidates or []) if node_id in self.graph
            ),
        }
        if len(self.diagnostics) < self.limits.max_diagnostics:
            self.diagnostics.append(diagnostic)
        else:
            self.diagnostics_truncated = True
        return unresolved_id if status in {"ambiguous", "unresolved"} else None

    def build(self) -> tuple[Graph, dict[str, Any]]:
        self.check_deadline(force=True)
        self.add_node(
            self.repository_id,
            self.repository.get("name", "repository"),
            "Repository",
            ".",
            owner=self.repository.get("owner"),
            url=self.repository.get("url"),
            commit_sha=self.repository.get("commit_sha"),
        )
        self.check_deadline(force=True)
        self._create_structure()
        self.check_deadline(force=True)
        self._create_definitions()
        self.check_deadline(force=True)
        SymbolResolver(self).resolve()
        self.check_deadline(force=True)
        self._validate_symbol_indexes()
        logger.info(
            "static_graph_built",
            extra={
                "node_count": self.graph.number_of_nodes(),
                "edge_count": self.edge_count,
                "truncated": bool(self.truncation_reasons),
            },
        )
        return self.graph, {
            "repository_node_id": self.repository_id,
            "resolution_diagnostics": self.diagnostics,
            "reference_counts": dict(self.diagnostic_counts),
            "truncation_reasons": sorted(self.truncation_reasons),
            "diagnostics_truncated": self.diagnostics_truncated,
        }

    def _validate_symbol_indexes(self) -> None:
        """Ensure truncation never leaves symbol indexes pointing outside the graph."""
        for index_name, index in (
            ("modules", self.modules),
            ("packages", self.packages),
            ("symbols", self.symbols),
        ):
            missing = [
                node_id
                for node_ids in index.values()
                for node_id in node_ids
                if node_id not in self.graph
            ]
            if missing:
                logger.error(
                    "graph_symbol_index_inconsistent",
                    extra={
                        "index_name": index_name,
                        "missing_node_ids": missing[:10],
                        "missing_count": len(missing),
                    },
                )
                raise RuntimeError(f"{index_name} symbol index references missing graph nodes")
        for bindings in self.bindings.values():
            missing = [
                node_id
                for node_id, _, _ in bindings.values()
                if node_id is not None and node_id not in self.graph
            ]
            if missing:
                logger.error(
                    "graph_import_binding_inconsistent",
                    extra={
                            "missing_node_ids": missing[:10],
                        "missing_count": len(missing),
                    },
                )
                raise RuntimeError("Import binding references a missing graph node")
        if self.edge_count != self.graph.number_of_edges():
            raise RuntimeError("Graph edge counter does not match stored edges")

    def _create_structure(self) -> None:
        package_paths: dict[str, str] = {}
        for item in self.files:
            path = item.get("path", "")
            module_name = item.get("module") or _module_name(path)
            self.module_for_path[path] = module_name
            package_parts = module_name.split(".")[:-1]
            if PurePosixPath(path).name == "__init__.py" and module_name:
                package_parts = module_name.split(".")
            for index in range(1, len(package_parts) + 1):
                package_name = ".".join(package_parts[:index])
                package_paths.setdefault(package_name, "/".join(package_parts[:index]))

        for package_name in sorted(package_paths, key=lambda name: (name.count("."), name)):
            path = package_paths[package_name]
            node_id = stable_graph_id(self.repository, "Package", path, package_name)
            if self.add_node(node_id, package_name, "Package", path):
                self.packages.setdefault(package_name, []).append(node_id)
                parent = package_name.rpartition(".")[0]
                parent_nodes = self.packages.get(parent, []) if parent else []
                source_id = parent_nodes[0] if parent_nodes else self.repository_id
                self.add_edge(source_id, node_id, "CONTAINS")
            else:
                self.omitted_packages.add(package_name)

        for item in self.files:
            path = item.get("path", "")
            module_name = self.module_for_path[path]
            module_label = module_name or path.removesuffix(".py")
            module_id = stable_graph_id(self.repository, "Module", path, module_label)
            file_id = stable_graph_id(self.repository, "File", path, path)
            if not self.add_node(
                module_id,
                module_label,
                "Module",
                path,
                status=item.get("status"),
                kind=item.get("kind"),
            ):
                self.omitted_modules.add(module_name)
                continue
            self.module_id_by_path[path] = module_id
            self.modules.setdefault(module_name, []).append(module_id)
            if self.add_node(
                file_id,
                path,
                "File",
                path,
                sha256=item.get("hash"),
                size=item.get("size"),
                status=item.get("status"),
            ):
                self.add_edge(module_id, file_id, "CONTAINS")
            parent_package = module_name
            if PurePosixPath(path).name != "__init__.py":
                parent_package = module_name.rpartition(".")[0]
            package_ids = self.packages.get(parent_package, []) if parent_package else []
            if package_ids:
                self.add_edge(package_ids[0], module_id, "CONTAINS")
            else:
                self.add_edge(self.repository_id, module_id, "CONTAINS")

    def _create_definitions(self) -> None:
        for item in self.files:
            path = item.get("path", "")
            module_name = self.module_for_path.get(path, "")
            module_id = self.module_id_by_path.get(path)
            if not module_id or item.get("status") != "success":
                continue
            parent_nodes: dict[str, str] = {"": module_id}
            entries = [
                ("Class", value) for value in item.get("classes", [])
            ] + [
                ("Method" if value.get("kind") == "method" else "Function", value)
                for value in item.get("functions", [])
            ]
            entries.sort(key=lambda pair: (pair[1].get("line", 0), pair[0], pair[1].get("qualified_name", "")))
            for node_type, definition in entries:
                qualified_name = definition.get("qualified_name", definition.get("name", ""))
                definition_identity = f"{qualified_name}:{definition.get('line', 0)}"
                node_id = stable_graph_id(self.repository, node_type, path, definition_identity)
                if not self.add_node(
                    node_id,
                    qualify(module_name, qualified_name),
                    node_type,
                    path,
                    line=definition.get("line"),
                    end_line=definition.get("end_line"),
                    docstring_present=bool(definition.get("docstring")),
                    is_async=definition.get("is_async"),
                    parameters=[
                        {
                            "name": parameter.get("name"),
                            "kind": parameter.get("kind"),
                            "has_default": parameter.get("default") is not None,
                        }
                        for parameter in definition.get("parameters", [])[:100]
                    ],
                    parameter_count=len(definition.get("parameters", [])),
                    parameters_truncated=len(definition.get("parameters", [])) > 100,
                    parameter_values_omitted=True,
                    bases=definition.get("bases"),
                ):
                    self.omitted_symbols.add(qualify(module_name, qualified_name))
                    continue
                self.symbols.setdefault(qualify(module_name, qualified_name), []).append(node_id)
                parent_name = qualified_name.rpartition(".")[0]
                parent_id = parent_nodes.get(parent_name, module_id)
                self.add_edge(parent_id, node_id, "DEFINES")
                parent_nodes[qualified_name] = node_id



def build_knowledge_graph(
    repository: dict[str, Any],
    files: list[dict[str, Any]],
    limits: GraphBuildLimits | None = None,
) -> tuple[Graph, dict[str, Any]]:
    """Construct a deterministic multigraph from repository AST result dictionaries."""
    started = time.perf_counter()
    builder = _GraphBuilder(repository, files, limits or GraphBuildLimits())
    graph, metadata = builder.build()
    metadata["graph_build_duration_ms"] = round((time.perf_counter() - started) * 1000, 3)
    return graph, metadata
