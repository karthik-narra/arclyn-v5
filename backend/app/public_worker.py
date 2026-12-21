"""Single-use public analysis worker. Never check out or execute repository files."""
import base64
import gzip
import io
import json
import re
import sys
import tarfile

import httpx
from fastapi import HTTPException
from pydantic import ValidationError

from .assistant import brief, services, store
from .assistant.chunks import Collector
from .assistant.vectors import Concepts
from .repository import DEFAULT_IGNORE_PATTERNS, compile_ignore_patterns, normalize_github_url
from .workspace import EXTRA_SUFFIXES, WorkspaceRequest, checked_analysis

MAX_COMPRESSED = 4_000_000
MAX_EXPANDED = 16_000_000
MAX_OUTPUT = 6_000_000


def download(url, revision="HEAD"):
    _, owner, name = normalize_github_url(url)
    target = f"https://codeload.github.com/{owner}/{name}/tar.gz/{revision}"
    data = bytearray()
    with httpx.stream("GET", target, follow_redirects=False, trust_env=False, timeout=8,
                      headers={"Accept-Encoding": "identity", "User-Agent": "Arclyn-V5"}) as response:
        if response.status_code != 200:
            raise HTTPException(502)
        for chunk in response.iter_raw(65536):
            if len(data) + len(chunk) > MAX_COMPRESSED:
                raise HTTPException(413)
            data.extend(chunk)
    return data


def sources(data):
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
        raw = stream.read(MAX_EXPANDED + 1)
    if len(raw) > MAX_EXPANDED:
        raise HTTPException(413)
    files = []
    total = omitted = 0
    ignore = compile_ignore_patterns(DEFAULT_IGNORE_PATTERNS)
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        for count, member in enumerate(archive, 1):
            if count > 2000:
                raise HTTPException(413)
            path = member.name.partition("/")[2]
            if not path.lower().endswith((".py", *EXTRA_SUFFIXES)):
                continue
            if not member.isfile() or member.issparse() or ignore.match_file(path):
                omitted += 1
                continue
            total += member.size
            if not 0 <= member.size <= 150_000 or total > 750_000 or len(files) >= 100:
                raise HTTPException(413)
            source = archive.extractfile(member).read().decode("utf-8-sig")
            files.append({"path": path, "source": source})
        commit = archive.pax_headers.get("comment", "")
    return WorkspaceRequest(files=files, polyglot=True), commit, omitted


def validate_revision(value):
    if (not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_./-]{0,99}", value)
            or ".." in value or any(part in ("", ".") for part in value.split("/"))):
        raise ValueError("Unsupported public revision")
    return value


def analyze(url, *, revision=None, workspace=None):
    _, owner, name = normalize_github_url(url)
    archive = download(url, validate_revision(revision)) if revision else download(url)
    request, commit, omitted = sources(archive)
    request.include_source = workspace is not None
    collector = Collector()
    report = checked_analysis(request, collector)
    if len(report["nodes"]) > 1500 or len(report["edges"]) > 4000:
        raise HTTPException(413)
    report["origin"] = "github"
    repo = report["repository"]
    repo.update(owner=owner, name=name, url=f"https://github.com/{owner}/{name}")
    if revision:
        repo["requested_ref"] = revision
    if re.fullmatch("[0-9a-f]{40}", commit):
        repo["commit_sha"] = commit
    else:
        report["origin"] = "github (revision is a selected-content digest)"
    if workspace is not None:
        workspace.update(report)
    index = store.build(report, collector.finish(report), Concepts())
    index["configuration"] = {"experimental": False}
    result = services.sections(index, None, None, "complete", None, None)
    if omitted:
        result["analysis"]["warnings"].append(f"{omitted} ignored or non-regular source entries")
    result["brief"] = brief.project(result, "complete", index)
    return result


def package(report, workspace=None):
    title = "arclyn-" + report["snapshot"][:12]
    body = {"report": report, "exports": {}}
    if len(services.render(title, report, "json")) > 1_200_000:
        raise HTTPException(413)
    if workspace is None:
        for fmt in ("pdf", "md", "csv", "zip"):
            data = services.render(title, report, fmt)
            body["exports"][fmt] = base64.b64encode(data).decode("ascii")
    else:
        body["workspace"] = workspace
    encoded = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
    if len(encoded) > MAX_OUTPUT:
        raise HTTPException(413)
    return encoded


if __name__ == "__main__":
    if sys.platform == "linux":
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (340 * 1024**2,) * 2)
        resource.setrlimit(resource.RLIMIT_CPU, (15, 16))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        job = json.loads(sys.stdin.buffer.read(1024))
        workspace = {} if job["workspace"] else None
        result = analyze(job["url"], revision=job["revision"], workspace=workspace)
        sys.stdout.buffer.write(package(result, workspace))
    except HTTPException as exc:
        sys.exit({413: 13, 504: 14, 502: 12}.get(exc.status_code, 22))
    except (MemoryError, RecursionError):
        sys.exit(13)
    except httpx.TimeoutException:
        sys.exit(14)
    except (httpx.HTTPError, tarfile.TarError, gzip.BadGzipFile, EOFError):
        sys.exit(12)
    except (ValidationError, UnicodeError):
        sys.exit(22)
