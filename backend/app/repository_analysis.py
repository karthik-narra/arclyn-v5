"""Repository-level orchestration and aggregation."""

from __future__ import annotations

import ast
import hashlib
import logging
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .analyzer.parser import analyze_parsed_source, analyze_source
from .quality.errors import QualityAnalysisTimeoutError
from .repository import (
    DiscoveryResult,
    RepositoryInfo,
    RepositoryTimeoutError,
    clone_repository,
    discover_files,
)

logger = logging.getLogger(__name__)


def stable_symbol_id(
    owner: str,
    repository: str,
    commit_sha: str,
    relative_path: str,
    qualified_name: str,
    kind: str,
) -> str:
    """Generate a deterministic symbol identifier for future graph construction."""
    payload = "\0".join(
        [owner, repository, commit_sha, relative_path, qualified_name, kind]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _module_name(relative_path: str) -> str:
    path = Path(relative_path)
    parts = list(path.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _internal_and_external_imports(
    imports: list[dict[str, Any]],
    module_names: set[str],
    package_names: set[str],
    path: str,
) -> tuple[list[str], list[str]]:
    internal: set[str] = set()
    external: set[str] = set()
    package = Path(path).parent.parts
    for statement in imports:
        if statement["kind"] == "from":
            level = statement["level"]
            base = statement["module"] or ""
            if level:
                if level > len(package):
                    continue
                prefix = package[:len(package) + 1 - level]
                base = ".".join([*prefix, base]) if base else ".".join(prefix)
            names = [base]
        else:
            names = [item["name"] for item in statement["names"]]
        for name in names:
            if name in module_names or name.split(".", 1)[0] in package_names:
                internal.add(name)
            else:
                external.add(name)

    return sorted(internal), sorted(external)


def analyze_repository(
    url: str,
    owner: str,
    name: str,
    reference: str | None,
    ignore_patterns: list[str] | None = None,
    max_file_size: int = 2_000_000,
    max_files: int = 5_000,
    max_total_size: int = 100_000_000,
    max_workers: int = 4,
    clone_timeout: int = 60,
    analysis_timeout: int = 300,
    git_runner: Callable[..., RepositoryInfo] = clone_repository,
    discovery_runner: Callable[..., DiscoveryResult] = discover_files,
    file_analysis_callback: Callable[
        [str, ast.Module, dict[str, Any], str], dict[str, Any]
    ] | None = None,
    config_callback: Callable[[str, str], None] | None = None,
    local_sources: dict[str, str] | None = None,
    language_callback: Callable[[str,str],None] | None = None,
    extra_suffixes: tuple[str,...] = (),
    include_readme: bool = False,
) -> dict[str, Any]:
    """Clone, discover, and analyze a repository, always cleaning temporary files."""
    started_at = datetime.now(timezone.utc)
    started_monotonic = time.monotonic()
    deadline = started_monotonic + analysis_timeout
    with tempfile.TemporaryDirectory(prefix="codegraph-ai-") as temporary_directory:
        clone_path = Path(temporary_directory) / "repository"
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RepositoryTimeoutError("Repository analysis timed out")
        repository = git_runner(
            url,
            owner,
            name,
            reference,
            clone_path,
            timeout_seconds=min(clone_timeout, remaining),
        )
        if time.monotonic() >= deadline:
            raise RepositoryTimeoutError("Repository analysis timed out")
        discovery = discovery_runner(
            clone_path,
            ignore_patterns=ignore_patterns,
            max_file_size=max_file_size,
            max_files=max_files,
            max_total_size=max_total_size,
            **({"deadline": deadline} if discovery_runner is discover_files else {}),
            **({"include_readme": True} if (include_readme or config_callback) and discovery_runner is discover_files else {}),
            **({"extra_suffixes": extra_suffixes} if extra_suffixes and discovery_runner is discover_files else {}),
        )
        if time.monotonic() >= deadline:
            raise RepositoryTimeoutError("Repository analysis timed out")

        def read_source(item):
            if local_sources is None:
                return item.absolute_path.read_text(encoding="utf-8-sig")
            return local_sources[item.path].removeprefix("\ufeff").replace("\r\n","\n").replace("\r","\n")

        if language_callback:
            for item in discovery.files:
                if time.monotonic() >= deadline:
                    raise RepositoryTimeoutError("Repository analysis timed out")
                if item.kind == "language":
                    try:
                        language_callback(item.path,read_source(item))
                    except (UnicodeError,OSError):
                        language_callback(item.path,"")
        if config_callback:
            for item in discovery.files:
                if item.kind == "config" and item.size <= 100_000 and Path(item.path).name.lower() in {
                    "pyproject.toml", "requirements.txt", "setup.cfg", "tox.ini", "readme.md"
                }:
                    try:
                        config_callback(item.path, read_source(item))
                    except (UnicodeError, OSError):
                        continue

        python_files = [item for item in discovery.files if item.kind in {"python", "test"}]
        module_names = {
            _module_name(item.path)
            for item in python_files
            if _module_name(item.path)
        }
        package_names = {
            module.split(".", 1)[0]
            for module in module_names
        }

        def analyze_one(item: Any) -> dict[str, Any]:
            file_started = time.perf_counter()
            try:
                source = read_source(item)
                if file_analysis_callback is None:
                    result = analyze_source(source, item.path)
                else:
                    tree = ast.parse(source, filename=item.path, type_comments=True)
                    result = analyze_parsed_source(source, item.path, tree)
                    result["quality_analysis"] = file_analysis_callback(
                        source,
                        tree,
                        result,
                        item.path,
                    )
                internal, external = _internal_and_external_imports(
                    result["imports"], module_names, package_names, item.path
                )
                result["path"] = item.path
                result["module"] = _module_name(item.path)
                result["kind"] = item.kind
                result["hash"] = item.sha256
                result["size"] = item.size
                result["analysis_duration_ms"] = round((time.perf_counter() - file_started) * 1000, 3)
                result["status"] = "success"
                result["error"] = None
                result["candidate_internal_imports"] = internal
                result["candidate_external_imports"] = external
                seen_symbols: set[tuple[str, str]] = set()
                for symbol in [
                    *(("function", function) for function in result["functions"]),
                    *(("class", class_item) for class_item in result["classes"]),
                ]:
                    symbol_kind, symbol_data = symbol
                    identity = symbol_data["qualified_name"]
                    key = (symbol_kind, identity)
                    if key in seen_symbols:
                        identity += f":{symbol_data['line']}"
                    seen_symbols.add(key)
                    symbol_data["id"] = stable_symbol_id(
                        repository.owner,
                        repository.name,
                        repository.commit_sha,
                        item.path,
                        identity,
                        symbol_kind,
                    )
                return result
            except SyntaxError as error:
                return {
                    "path": item.path,
                    "module": _module_name(item.path),
                    "kind": item.kind,
                    "hash": item.sha256,
                    "size": item.size,
                    "analysis_duration_ms": round((time.perf_counter() - file_started) * 1000, 3),
                    "status": "failed",
                    "error": {
                        "message": "Invalid Python syntax.",
                        "line": error.lineno,
                        "column": error.offset,
                    },
                    "functions": [],
                    "classes": [],
                    "imports": [],
                    "calls": [],
                    "statistics": {
                        "total_lines": 0,
                        "blank_lines": 0,
                        "comment_lines": 0,
                        "code_lines": 0,
                        "functions": 0,
                        "methods": 0,
                        "classes": 0,
                        "import_statements": 0,
                        "calls": 0,
                        "parameters": 0,
                    },
                    "candidate_internal_imports": [],
                    "candidate_external_imports": [],
                }
            except (OSError, UnicodeDecodeError):
                return {
                    "path": item.path,
                    "module": _module_name(item.path),
                    "kind": item.kind,
                    "hash": item.sha256,
                    "size": item.size,
                    "analysis_duration_ms": round((time.perf_counter() - file_started) * 1000, 3),
                    "status": "failed",
                    "error": {"message": "File could not be read."},
                    "functions": [],
                    "classes": [],
                    "imports": [],
                    "calls": [],
                    "statistics": {
                        "total_lines": 0,
                        "blank_lines": 0,
                        "comment_lines": 0,
                        "code_lines": 0,
                        "functions": 0,
                        "methods": 0,
                        "classes": 0,
                        "import_statements": 0,
                        "calls": 0,
                        "parameters": 0,
                    },
                    "candidate_internal_imports": [],
                    "candidate_external_imports": [],
                }

        file_results: list[dict[str, Any]] = []
        worker_count = max(1, min(max_workers, 16))
        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            for batch_start in range(0, len(python_files), worker_count):
                if time.monotonic() >= deadline:
                    break
                batch = python_files[batch_start : batch_start + worker_count]
                futures = {
                    executor.submit(analyze_one, item): item for item in batch
                }
                remaining = max(0, deadline - time.monotonic())
                completed, unfinished = wait(futures, timeout=remaining)

                for future in sorted(completed, key=lambda item: futures[item].path):
                    item = futures[future]
                    try:
                        file_results.append(future.result())
                    except QualityAnalysisTimeoutError:
                        raise
                    except Exception as error:
                        logger.error(
                            "repository_file_analysis_failed",
                            extra={
                                "error_type": type(error).__name__,
                            },
                        )
                        file_results.append(
                            {
                                "path": item.path,
                                "module": _module_name(item.path),
                                "kind": item.kind,
                                "hash": item.sha256,
                                "size": item.size,
                                "status": "failed",
                                "error": {"message": "File analysis failed."},
                                "functions": [],
                                "classes": [],
                                "imports": [],
                                "calls": [],
                                "statistics": {},
                                "candidate_internal_imports": [],
                                "candidate_external_imports": [],
                            }
                        )

                if unfinished:
                    for future in unfinished:
                        future.cancel()
                    break

        file_results.sort(key=lambda item: item["path"])
        successful = [item for item in file_results if item["status"] == "success"]
        failed = [item for item in file_results if item["status"] == "failed"]
        source_file_count = sum(item.kind == "python" for item in python_files)
        test_file_count = sum(item.kind == "test" for item in python_files)
        configuration_file_count = sum(
            item.kind == "config" for item in discovery.files
        )
        statistics = {
            "total_files": len(discovery.files) + len(discovery.skipped),
            "analyzed_python_files": len(python_files),
            "configuration_files": configuration_file_count,
            "total_lines_of_code": sum(
                item.get("statistics", {}).get("code_lines", 0)
                for item in successful
            ),
            "functions": sum(
                item.get("statistics", {}).get("functions", 0)
                for item in successful
            ),
            "methods": sum(
                item.get("statistics", {}).get("methods", 0)
                for item in successful
            ),
            "classes": sum(
                item.get("statistics", {}).get("classes", 0)
                for item in successful
            ),
            "imports": sum(
                item.get("statistics", {}).get("import_statements", 0)
                for item in successful
            ),
            "function_calls": sum(
                item.get("statistics", {}).get("calls", 0)
                for item in successful
            ),
            "source_files": source_file_count,
            "test_files": test_file_count,
            "successful_files": len(successful),
            "skipped_files": len(discovery.skipped),
            "failed_files": len(failed),
        }
        largest = sorted(
            (
                {
                    "path": item["path"],
                    "size": item["size"],
                    "lines": item.get("statistics", {}).get("total_lines", 0),
                }
                for item in successful
            ),
            key=lambda item: (-item["lines"], item["path"]),
        )[:10]

        elapsed = time.monotonic() - started_monotonic
        if elapsed >= analysis_timeout:
            raise RepositoryTimeoutError("Repository analysis timed out")
        completed_at = datetime.now(timezone.utc)

        return {
            "repository": {
                "owner": repository.owner,
                "name": repository.name,
                "url": repository.url,
                "branch": repository.branch,
                "tag": repository.tag,
                "requested_ref": repository.requested_ref,
                "commit_sha": repository.commit_sha,
                "commit_metadata": {
                    "subject": repository.commit_subject,
                    "committed_at": repository.committed_at,
                },
            },
            "analysis": {
                "started_at": started_at.isoformat().replace("+00:00", "Z"),
                "completed_at": completed_at.isoformat().replace("+00:00", "Z"),
                "duration_ms": round(elapsed * 1000, 3),
            },
            "directory_tree": discovery.directory_tree,
            "metrics": statistics,
            "largest_python_files": largest,
            "files": file_results,
            "skipped": discovery.skipped,
        }
