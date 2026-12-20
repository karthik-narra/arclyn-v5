"""Predeclared, repository-disjoint calendar cohorts for the snapshot study."""
import json
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..repository import _run_git, normalize_github_url
from .acquire import ROOT

CACHE = ROOT / "datasets" / "snapshot-study"
COHORTS = {
    "train": (2022, (
        "pallets/flask", "pallets/werkzeug", "pallets/jinja", "psf/requests",
        "urllib3/urllib3", "encode/httpx", "encode/starlette", "marshmallow-code/marshmallow",
        "pytest-dev/pytest", "python-attrs/attrs", "python/mypy", "pydantic/pydantic",
        "aio-libs/aiohttp", "boto/boto3", "sqlalchemy/alembic", "pypa/packaging",
    )),
    "validation": (2023, (
        "agronholm/anyio", "python-trio/trio", "encode/uvicorn", "sphinx-doc/sphinx",
        "PyCQA/pylint", "pytest-dev/pluggy",
    )),
    "test": (2024, (
        "fastapi/fastapi", "Textualize/rich", "tox-dev/tox", "python-babel/babel",
        "pypa/virtualenv", "HypothesisWorks/hypothesis", "pypa/pip", "mitmproxy/mitmproxy",
    )),
}


def run(repo, *args, timeout=45):
    result = _run_git(["-C", str(repo), *args], timeout)
    if result.returncode:
        raise RuntimeError("Git operation failed")
    return result.stdout


def acquire_one(spec):
    split, year, slug = spec
    url, _, _ = normalize_github_url("https://github.com/" + slug)
    folder = CACHE / slug.replace("/", "--")
    if folder.exists():
        return
    try:
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            dest = Path(tmp) / "repo"
            result = _run_git(["clone", "--single-branch", "--no-checkout", "--no-tags",
                               "--no-recurse-submodules", f"--shallow-since={year-1}-01-01T00:00:00Z",
                               "--", url, str(dest)], 110)
            if result.returncode:
                raise RuntimeError("clone")
            size = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())
            if size > 130_000_000:
                raise ValueError("size")
            pins = {}
            for key, date in (("start", f"{year}-01-01"), ("snapshot", f"{year}-07-01"),
                              ("end", f"{year+1}-01-01")):
                sha = run(dest, "rev-list", "--first-parent", "-1", "--before=" + date + "T00:00:00Z", "HEAD").strip()
                if not re.fullmatch("[0-9a-f]{40}", sha):
                    raise ValueError("missing history")
                pins[key] = sha
            if run(dest, "rev-list", "-1", "--after=" + str(year+1) + "-01-01T00:00:00Z", "HEAD").strip() == "":
                raise ValueError("censored")
            (dest / ".git" / "study.json").write_text(json.dumps(pins))
            dest.rename(folder)
            print(slug, size, flush=True)
    except (RuntimeError, ValueError, OSError, TimeoutError) as error:
        print(slug, "unavailable", type(error).__name__, flush=True)


if __name__ == "__main__":
    CACHE.mkdir(parents=True, exist_ok=True)
    specs = [(split, year, slug) for split, (year, slugs) in COHORTS.items() for slug in slugs]
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(acquire_one, specs))
