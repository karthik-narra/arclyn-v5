import subprocess
from pathlib import Path
import tempfile
from datetime import datetime, timezone

import pytest

from backend.app import repository
from backend.app import repository_analysis
from backend.app.repository import (
    DiscoveryResult,
    DiscoveredFile,
    RepositoryInfo,
    RepositoryTimeoutError,
    RepositoryResourceError,
    RepositoryValidationError,
    discover_files,
    normalize_github_url,
    validate_reference,
)
from backend.app.repository_analysis import analyze_repository, stable_symbol_id


@pytest.mark.parametrize(
    ("url", "owner", "name"),
    [
        ("https://github.com/octocat/Hello-World", "octocat", "Hello-World"),
        ("https://github.com/octocat/Hello-World.git/", "octocat", "Hello-World"),
    ],
)
def test_normalize_github_url(url: str, owner: str, name: str) -> None:
    normalized, actual_owner, actual_name = normalize_github_url(url)
    assert normalized == f"https://github.com/{owner}/{name}.git"
    assert (actual_owner, actual_name) == (owner, name)


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/octocat/hello",
        "https://evil.example/octocat/hello",
        "https://github.com/octocat/hello?token=secret",
        "https://github.com/octocat",
        "https://user@github.com/octocat/hello",
        "https://github.com/../../etc",
    ],
)
def test_malicious_or_invalid_github_urls_are_rejected(url: str) -> None:
    with pytest.raises(RepositoryValidationError):
        normalize_github_url(url)


def test_reference_validation_rejects_malicious_references() -> None:
    assert validate_reference("feature/ast") == "feature/ast"
    for reference in ("", "-bad", "../bad", "bad;rm", "bad..name", "bad/name/"):
        with pytest.raises(RepositoryValidationError):
            validate_reference(reference)


def test_discovery_respects_ignore_rules_and_file_types(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "pkg" / "good.py").write_text("def good():\n    pass\n", encoding="utf-8")
    (tmp_path / "pkg" / "bad.txt").write_text("not python", encoding="utf-8")
    (tmp_path / "pkg" / "test_good.py").write_text("def test_good():\n    pass\n", encoding="utf-8")
    (tmp_path / "tests" / "test_data.txt").write_text("not Python", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'sample'\n", encoding="utf-8")
    (tmp_path / "ignored.py").write_text("def ignored():\n    pass\n", encoding="utf-8")

    result = discover_files(tmp_path)

    paths = [item.path for item in result.files]
    assert "pkg/good.py" in paths
    assert "pkg/test_good.py" in paths
    assert "ignored.py" not in paths
    assert all(item.kind in {"python", "test", "config"} for item in result.files)
    assert {item.path for item in result.files if item.kind == "config"} == {
        "pyproject.toml"
    }
    assert {"path": "tests/test_data.txt", "reason": "unsupported"} in result.skipped


def test_discovery_rejects_symlinks(tmp_path: Path) -> None:
    target = tmp_path / "target.py"
    target.write_text("def target():\n    pass\n", encoding="utf-8")
    link = tmp_path / "link.py"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks unavailable")

    result = discover_files(tmp_path)

    assert "link.py" not in [item.path for item in result.files]
    assert {"path": "link.py", "reason": "symlink"} in result.skipped


def test_discovery_resource_limits(tmp_path: Path) -> None:
    (tmp_path / "large.py").write_text("x" * 100, encoding="utf-8")
    result = discover_files(tmp_path, max_file_size=10)
    assert {"path": "large.py", "reason": "oversized", "size": 100} in result.skipped

    with pytest.raises(RepositoryResourceError):
        discover_files(tmp_path, max_total_size=10)


def test_repository_aggregation_and_partial_failures(tmp_path: Path) -> None:
    repository_dir = tmp_path / "checkout"
    repository_dir.mkdir()
    (repository_dir / "pkg").mkdir()
    (repository_dir / "pkg" / "good.py").write_text(
        "import os\nclass A:\n    def run(self):\n        return os.getcwd()\n",
        encoding="utf-8",
    )
    (repository_dir / "pkg" / "bad.py").write_text("def broken(:\n", encoding="utf-8")

    def local_git_runner(url, owner, name, reference, destination, timeout_seconds):
        import shutil

        shutil.copytree(repository_dir, destination)
        from backend.app.repository import RepositoryInfo

        return RepositoryInfo(owner, name, url, reference, "main", None, "0" * 40)

    result = analyze_repository(
        "https://github.com/test/repository.git",
        "test",
        "repository",
        None,
        git_runner=local_git_runner,
    )

    assert result["metrics"]["analyzed_python_files"] == 2
    assert result["metrics"]["successful_files"] == 1
    assert result["metrics"]["failed_files"] == 1
    assert result["metrics"]["classes"] == 1
    assert result["metrics"]["methods"] == 1
    assert result["directory_tree"]["type"] == "directory"
    started_at = datetime.fromisoformat(result["analysis"]["started_at"].replace("Z", "+00:00"))
    completed_at = datetime.fromisoformat(result["analysis"]["completed_at"].replace("Z", "+00:00"))
    assert started_at.tzinfo is not None
    assert completed_at.tzinfo is not None
    assert started_at.utcoffset() == completed_at.utcoffset() == timezone.utc.utcoffset(started_at)
    elapsed_ms = (completed_at - started_at).total_seconds() * 1000
    assert result["analysis"]["duration_ms"] >= 0
    assert abs(elapsed_ms - result["analysis"]["duration_ms"]) < 50


def test_repository_metrics_account_for_configuration_files_and_all_buckets() -> None:
    def fake_git_runner(url, owner, name, reference, destination, timeout_seconds):
        return RepositoryInfo(owner, name, url, reference, "main", None, "0" * 40)

    def fake_discovery_runner(repository_path: Path, **kwargs) -> DiscoveryResult:
        discovered_files: list[DiscoveredFile] = []
        for index in range(91):
            if index < 8:
                relative_path = f"tests/test_{index:03}.py"
            else:
                relative_path = f"src/module_{index:03}.py"
            file_path = repository_path / relative_path
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text("def item():\n    return 1\n", encoding="utf-8")
            discovered_files.append(
                DiscoveredFile(
                    path=relative_path,
                    absolute_path=file_path,
                    kind="test" if index < 8 else "python",
                    size=file_path.stat().st_size,
                    sha256=str(index),
                )
            )

        for index in range(15):
            relative_path = f"config/config_{index:02}.toml"
            config_path = repository_path / relative_path
            config_path.parent.mkdir(parents=True, exist_ok=True)
            config_path.write_text("[tool]\n", encoding="utf-8")
            discovered_files.append(
                DiscoveredFile(
                    path=relative_path,
                    absolute_path=config_path,
                    kind="config",
                    size=config_path.stat().st_size,
                    sha256=str(index),
                )
            )

        return DiscoveryResult(
            files=discovered_files,
            skipped=[
                {"path": f"ignored/file_{index:02}.bin", "reason": "unsupported"}
                for index in range(63)
            ],
            directory_tree={"name": ".", "type": "directory", "children": {}},
            total_size=0,
        )

    result = analyze_repository(
        "https://github.com/test/repository.git",
        "test",
        "repository",
        None,
        git_runner=fake_git_runner,
        discovery_runner=fake_discovery_runner,
    )
    metrics = result["metrics"]

    assert metrics["total_files"] == 169
    assert metrics["analyzed_python_files"] == 91
    assert metrics["source_files"] == 83
    assert metrics["test_files"] == 8
    assert metrics["configuration_files"] == 15
    assert metrics["skipped_files"] == 63
    assert metrics["successful_files"] == 91
    assert metrics["failed_files"] == 0
    assert metrics["total_files"] == (
        metrics["analyzed_python_files"]
        + metrics["configuration_files"]
        + metrics["skipped_files"]
    )
    assert metrics["analyzed_python_files"] == (
        metrics["source_files"] + metrics["test_files"]
    )
    assert metrics["analyzed_python_files"] == (
        metrics["successful_files"] + metrics["failed_files"]
    )


def test_repository_timestamps_use_wall_clock_and_duration_uses_monotonic(monkeypatch) -> None:
    wall_times = iter(
        [
            datetime(2026, 12, 16, 6, 0, tzinfo=timezone.utc),
            datetime(2026, 12, 16, 6, 0, 0, 5_000, tzinfo=timezone.utc),
        ]
    )
    monotonic_times = iter([100.0, 100.0, 100.0, 100.0, 100.005])
    monkeypatch.setattr(repository_analysis, "datetime", type("FixedDateTime", (), {"now": staticmethod(lambda tz: next(wall_times))}))
    monkeypatch.setattr(repository_analysis.time, "monotonic", lambda: next(monotonic_times))

    def fake_git_runner(url, owner, name, reference, destination, timeout_seconds):
        return RepositoryInfo(owner, name, url, reference, "main", None, "0" * 40)

    def fake_discovery_runner(*args, **kwargs):
        from backend.app.repository import DiscoveryResult

        return DiscoveryResult([], [], {"name": ".", "type": "directory", "children": {}}, 0)

    result = analyze_repository(
        "https://github.com/test/repository.git",
        "test",
        "repository",
        None,
        git_runner=fake_git_runner,
        discovery_runner=fake_discovery_runner,
    )

    assert result["analysis"]["started_at"] == "2026-12-16T06:00:00Z"
    assert result["analysis"]["completed_at"] == "2026-12-16T06:00:00.005000Z"
    assert result["analysis"]["duration_ms"] == 5.0


def test_clone_repository_reports_default_branch(monkeypatch, tmp_path: Path) -> None:
    outputs = iter(
        [
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 0, "a" * 40 + "\n", ""),
            subprocess.CompletedProcess([], 0, "main\n", ""),
            subprocess.CompletedProcess([], 0, "Initial commit\x1f2026-12-01T10:00:00+00:00\n", ""),
        ]
    )
    monkeypatch.setattr(repository, "_run_git", lambda *args, **kwargs: next(outputs))

    result = repository.clone_repository(
        "https://github.com/test/repository.git",
        "test",
        "repository",
        None,
        tmp_path / "checkout",
    )

    assert result.branch == "main"
    assert result.tag is None


def test_stable_symbol_ids_are_deterministic() -> None:
    first = stable_symbol_id("owner", "repo", "a" * 40, "pkg/a.py", "A.run", "function")
    second = stable_symbol_id("owner", "repo", "a" * 40, "pkg/a.py", "A.run", "function")
    assert first == second
    assert len(first) == 24


def test_timeout_and_temporary_cleanup(monkeypatch, tmp_path: Path) -> None:
    def timed_out(*args, **kwargs):
        raise RepositoryTimeoutError("clone timed out")

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    before = set(tmp_path.glob("codegraph-ai-*"))
    with pytest.raises(RepositoryTimeoutError):
        analyze_repository(
            "https://github.com/test/repository.git",
            "test",
            "repository",
            None,
            git_runner=timed_out,
        )
    after = set(tmp_path.glob("codegraph-ai-*"))
    assert after == before
