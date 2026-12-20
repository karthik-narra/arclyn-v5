"""Secure GitHub repository ingestion and repository file discovery."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import pathspec


GITHUB_HOST = "github.com"
OWNER_REPO_RE = re.compile(r"^([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}[A-Za-z0-9])?)/([A-Za-z0-9_.-]+)$")
REFERENCE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,255}$")
COMMIT_RE = re.compile(r"^[0-9A-Fa-f]{7,40}$")

DEFAULT_IGNORE_PATTERNS = [
    ".git/",
    ".github/",
    ".venv/",
    "venv/",
    "env/",
    "node_modules/",
    "__pycache__/",
    ".pytest_cache/",
    ".mypy_cache/",
    ".ruff_cache/",
    "dist/",
    "build/",
    "vendor/",
    "third_party/",
    "site-packages/",
]


class RepositoryError(Exception):
    """Base class for repository ingestion errors."""


class RepositoryValidationError(RepositoryError):
    """Raised when a repository URL or reference is invalid."""


class RepositoryTimeoutError(RepositoryError):
    """Raised when a repository operation times out."""


class RepositoryResourceError(RepositoryError):
    """Raised when repository resource limits are exceeded."""


@dataclass(frozen=True)
class RepositoryInfo:
    owner: str
    name: str
    url: str
    requested_ref: str | None
    branch: str | None
    tag: str | None
    commit_sha: str
    commit_subject: str | None = None
    committed_at: str | None = None


@dataclass(frozen=True)
class DiscoveredFile:
    path: str
    absolute_path: Path
    kind: str
    size: int
    sha256: str


@dataclass
class DiscoveryResult:
    files: list[DiscoveredFile]
    skipped: list[dict[str, object]]
    directory_tree: dict[str, object]
    total_size: int


def normalize_github_url(url: str) -> tuple[str, str, str]:
    """Validate and normalize a public GitHub HTTPS repository URL."""
    if not isinstance(url, str):
        raise RepositoryValidationError("repository_url must be a string")
    value = url.strip()
    if not value or any(ord(char) < 32 for char in value):
        raise RepositoryValidationError("repository_url is invalid")
    if not value.startswith("https://"):
        raise RepositoryValidationError("repository_url must use HTTPS")
    if "@" in value or "?" in value or "#" in value:
        raise RepositoryValidationError("repository_url must not contain credentials or fragments")

    without_scheme = value[len("https://"):]
    host_and_path = without_scheme.rstrip("/")
    if "/" not in host_and_path:
        raise RepositoryValidationError("repository_url is invalid")
    host, path = host_and_path.split("/", 1)
    if host.lower() != GITHUB_HOST:
        raise RepositoryValidationError("only github.com repositories are allowed")
    if "%" in path:
        raise RepositoryValidationError("encoded characters are not allowed in repository_url")
    path = path[:-4] if path.lower().endswith(".git") else path
    match = OWNER_REPO_RE.fullmatch(path)
    if not match:
        raise RepositoryValidationError("repository_url must have the form https://github.com/OWNER/REPOSITORY")
    owner, name = match.groups()
    if name in {".", ".."}:
        raise RepositoryValidationError("invalid repository name")
    normalized = f"https://github.com/{owner}/{name}.git"
    return normalized, owner, name


def validate_reference(reference: str | None) -> str | None:
    """Validate a user supplied branch, tag, or commit reference."""
    if reference is None:
        return None
    value = reference.strip()
    if not value:
        raise RepositoryValidationError("reference must not be blank")
    if (
        value.startswith("-") or ".." in value or value.endswith(".")
        or any(part.startswith(".") or part.endswith(".lock") for part in value.split("/"))
    ):
        raise RepositoryValidationError("reference is not a safe Git reference")
    if COMMIT_RE.fullmatch(value):
        return value
    if not REFERENCE_RE.fullmatch(value) or "//" in value or value.startswith("/") or value.endswith("/"):
        raise RepositoryValidationError("reference contains invalid characters")
    return value


def validate_github_url(url: str) -> str:
    """Compatibility-friendly public URL validator."""
    return normalize_github_url(url)[0]


def _git_environment() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ALLOW_PROTOCOL": "https",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GCM_INTERACTIVE": "Never",
        }
    )
    return env


def _run_git(arguments: list[str], timeout_seconds: float, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    command = [
        "git",
        "-c",
        f"core.hooksPath={os.devnull}",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "http.followRedirects=false",
        "-c",
        "filter.lfs.smudge=",
        "-c",
        "filter.lfs.process=",
        "-c",
        "filter.lfs.required=false",
        "-c",
        "protocol.file.allow=never",
        "-c",
        "protocol.ext.allow=never",
        "-c",
        "protocol.ssh.allow=never",
        "-c",
        "credential.helper=",
        "-c",
        "core.autocrlf=false",
        *arguments,
    ]
    try:
        return subprocess.run(
            command,
            cwd=str(cwd) if cwd is not None else None,
            env=_git_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise RepositoryTimeoutError("Git operation timed out") from error
    except FileNotFoundError as error:
        raise RepositoryError("Git executable is unavailable") from error


def clone_repository(
    url: str,
    owner: str,
    name: str,
    reference: str | None,
    destination: Path,
    timeout_seconds: int = 60,
) -> RepositoryInfo:
    """Clone a repository shallowly without submodules or hooks."""
    url, owner, name = normalize_github_url(url)
    reference = validate_reference(reference)
    deadline = time.monotonic() + timeout_seconds

    def run(arguments: list[str]) -> subprocess.CompletedProcess[str]:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RepositoryTimeoutError("Git operation timed out")
        return _run_git(arguments, remaining)

    clone_args = [
        "clone",
        "--depth",
        "1",
        "--no-recurse-submodules",
        "--no-tags",
        "--filter=blob:none",
    ]
    if reference is not None and COMMIT_RE.fullmatch(reference) is None:
        clone_args.extend(["--branch", reference])
    clone_args.extend(["--", url, str(destination)])

    result = run(clone_args)
    if result.returncode != 0:
        raise RepositoryError("Repository clone failed")

    if reference is not None and COMMIT_RE.fullmatch(reference):
        fetched = run(
            ["-C", str(destination), "fetch", "--depth", "1", "origin", reference],
        )
        if fetched.returncode != 0:
            raise RepositoryError("Requested commit could not be fetched")
        checked_out = run(
            ["-C", str(destination), "checkout", "--detach", reference],
        )
        if checked_out.returncode != 0:
            raise RepositoryError("Requested commit could not be checked out")

    commit_result = run(
        ["-C", str(destination), "rev-parse", "HEAD"],
    )
    if commit_result.returncode != 0:
        raise RepositoryError("Could not determine repository commit")
    commit_sha = commit_result.stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", commit_sha):
        raise RepositoryError("Git returned an invalid commit SHA")

    branch_result = run(
        ["-C", str(destination), "symbolic-ref", "--quiet", "--short", "HEAD"],
    )
    branch = branch_result.stdout.strip() if branch_result.returncode == 0 else None
    tag = None
    if (
        reference is not None
        and COMMIT_RE.fullmatch(reference) is None
        and branch is None
    ):
        tag = reference

    metadata_result = run(
        [
            "-C",
            str(destination),
            "log",
            "-1",
            "--format=%s%x1f%cI",
        ],
    )
    commit_subject = None
    committed_at = None
    if metadata_result.returncode == 0:
        metadata = metadata_result.stdout.rstrip("\r\n").rsplit("\x1f", 1)
        commit_subject = metadata[0].strip() or None
        if len(metadata) == 2:
            committed_at = metadata[1].strip() or None

    return RepositoryInfo(
        owner=owner,
        name=name,
        url=url,
        requested_ref=reference,
        branch=branch,
        tag=tag,
        commit_sha=commit_sha,
        commit_subject=commit_subject,
        committed_at=committed_at,
    )


def _is_test_file(relative_path: str) -> bool:
    path = Path(relative_path.lower())
    return (
        any(part in {"test", "tests"} for part in path.parts[:-1])
        or path.name.startswith("test_")
        or path.name.endswith("_test.py")
        or path.name in {"tests.py", "test.py", "conftest.py"}
    )


def _is_link(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def compile_ignore_patterns(patterns: list[str]) -> pathspec.PathSpec:
    try:
        return pathspec.PathSpec.from_lines("gitwildmatch", patterns)
    except (ValueError, re.error) as error:
        raise RepositoryValidationError("Invalid ignore pattern") from error


def _is_config_file(relative_path: str) -> bool:
    name = Path(relative_path).name.lower()
    config_names = {
        "pyproject.toml",
        "setup.cfg",
        "tox.ini",
        "requirements.txt",
        "requirements-dev.txt",
        "pipfile",
        "poetry.lock",
        "ruff.toml",
        "mypy.ini",
    }
    return name in config_names or name.endswith((".yaml", ".yml", ".json", ".toml", ".ini", ".cfg"))


def _build_directory_tree(paths: Iterable[str]) -> dict[str, object]:
    root: dict[str, object] = {"name": ".", "type": "directory", "children": {}}
    for path in sorted(set(paths)):
        node = root
        parts = Path(path).parts
        for index, part in enumerate(parts):
            children = node.setdefault("children", {})
            if not isinstance(children, dict):
                continue
            if index == len(parts) - 1:
                children[part] = {"name": part, "type": "file", "path": path}
            else:
                child = children.setdefault(part, {"name": part, "type": "directory", "children": {}})
                node = child
    return root


def discover_files(
    repository_path: Path,
    ignore_patterns: list[str] | None = None,
    max_file_size: int = 2_000_000,
    max_files: int = 5_000,
    max_total_size: int = 100_000_000,
    deadline: float | None = None,
    include_readme: bool = False,
    extra_suffixes: tuple[str, ...] = (),
) -> DiscoveryResult:
    """Discover repository Python and configuration files with resource controls."""
    repository_path = repository_path.resolve(strict=True)
    patterns = [*DEFAULT_IGNORE_PATTERNS, *(ignore_patterns or [])]
    gitignore = repository_path / ".gitignore"
    if not _is_link(gitignore) and gitignore.is_file():
        try:
            with gitignore.open("rb") as source:
                data = source.read(min(max_total_size, 262_144) + 1)
            if len(data) > min(max_total_size, 262_144):
                raise RepositoryResourceError("Ignore file size limit exceeded")
            lines = data.decode("utf-8-sig", errors="replace").splitlines()
            if len(lines) > 4096 or any(len(line) > 1024 for line in lines):
                raise RepositoryResourceError("Ignore pattern limit exceeded")
            patterns.extend(lines)
        except OSError as error:
            raise RepositoryError("Could not read ignore file") from error
    spec = compile_ignore_patterns(patterns)

    def check_deadline() -> None:
        if deadline is not None and time.monotonic() >= deadline:
            raise RepositoryTimeoutError("Repository discovery timed out")

    def walk_error(error: OSError) -> None:
        raise RepositoryError("Directory discovery failed") from error

    discovered: list[DiscoveredFile] = []
    skipped: list[dict[str, object]] = []
    total_size = 0

    entries = 0
    for root, dirs, files in os.walk(repository_path, topdown=True, onerror=walk_error, followlinks=False):
        check_deadline()
        root_path = Path(root)
        entries += len(dirs) + len(files)
        if entries > 100_000 or len(root_path.relative_to(repository_path).parts) > 64:
            raise RepositoryResourceError("Repository traversal limit exceeded")
        retained = []
        for directory in sorted(dirs):
            check_deadline()
            if directory.lower() == ".git":
                continue
            candidate = root_path / directory
            relative = candidate.relative_to(repository_path).as_posix()
            if _is_link(candidate):
                skipped.append({"path": relative, "reason": "symlink"})
            elif not candidate.resolve().is_relative_to(repository_path):
                skipped.append({"path": relative, "reason": "path_traversal"})
            elif not spec.match_file(relative + "/"):
                retained.append(directory)
        dirs[:] = retained

        for filename in sorted(files):
            check_deadline()
            path = root_path / filename
            try:
                if _is_link(path):
                    relative = path.relative_to(repository_path).as_posix()
                    skipped.append({"path": relative, "reason": "symlink"})
                    continue
                resolved = path.resolve(strict=True)
                if repository_path not in resolved.parents and resolved != repository_path:
                    relative = path.relative_to(repository_path).as_posix()
                    skipped.append({"path": relative, "reason": "path_traversal"})
                    continue
                relative = path.relative_to(repository_path).as_posix()
            except (OSError, RuntimeError, ValueError):
                skipped.append(
                    {
                        "path": path.relative_to(repository_path).as_posix(),
                        "reason": "unreadable",
                    }
                )
                continue

            if spec.match_file(relative):
                skipped.append({"path": relative, "reason": "ignored"})
                continue
            try:
                size = path.stat().st_size
            except OSError:
                skipped.append({"path": relative, "reason": "unreadable"})
                continue
            total_size += size
            if total_size > max_total_size:
                raise RepositoryResourceError("Repository total size limit exceeded")

            if path.suffix.lower() == ".py":
                kind = "test" if _is_test_file(relative) else "python"
            elif path.suffix.lower() in extra_suffixes:
                kind = "language"
            elif _is_config_file(relative) or (include_readme and path.name.lower() == "readme.md"):
                kind = "config"
            else:
                kind = "unsupported"
            if kind == "unsupported":
                skipped.append({"path": relative, "reason": "unsupported"})
                continue
            if size > max_file_size:
                skipped.append({"path": relative, "reason": "oversized", "size": size})
                continue
            try:
                data = path.read_bytes()
            except OSError:
                skipped.append({"path": relative, "reason": "unreadable"})
                continue
            if b"\x00" in data:
                skipped.append({"path": relative, "reason": "binary"})
                continue
            if kind in {"python", "test"}:
                try:
                    data.decode("utf-8")
                except UnicodeDecodeError:
                    skipped.append({"path": relative, "reason": "unsupported_encoding"})
                    continue
            if len(discovered) >= max_files:
                raise RepositoryResourceError("Repository file count limit exceeded")
            file_hash = hashlib.sha256(data).hexdigest()
            discovered.append(
                DiscoveredFile(
                    path=relative,
                    absolute_path=path,
                    kind=kind,
                    size=size,
                    sha256=file_hash,
                )
            )

    discovered.sort(key=lambda item: item.path)
    skipped.sort(key=lambda item: str(item["path"]))
    tree = _build_directory_tree(item.path for item in discovered)
    return DiscoveryResult(files=discovered, skipped=skipped, directory_tree=tree, total_size=total_size)
