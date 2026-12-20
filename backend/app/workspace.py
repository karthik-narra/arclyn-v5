"""Single-snapshot analysis for the local workbench."""
from hashlib import sha256
import logging
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .repository import (
    DiscoveredFile, DiscoveryResult, RepositoryInfo, RepositoryResourceError,
    _build_directory_tree, _is_test_file, normalize_github_url, validate_reference,
    RepositoryValidationError, RepositoryTimeoutError, RepositoryError,
)
from .repository_analysis import analyze_repository
from .graph.builder import GraphBuildLimits, build_knowledge_graph
from .graph.errors import GraphAnalysisTimeoutError
from .quality.engine import QUALITY_CATEGORIES, analyze_file_quality
from .quality.models import QualityThresholds
from .quality.errors import QualityAnalysisTimeoutError
from .quality.report import build_repository_quality_report
from .quality.schemas import RepositoryQualityResponse
from .redaction import redact_analysis_payload
from .ml import features, registry
from .ml.prediction import LIMITATIONS, LOWER_FP_THRESHOLD, REFERENCE_VERSION
from .ml.explain import explain

router = APIRouter(tags=["Workspace"])
MAX_BYTES = 5_000_000
MAX_FILE = 500_000
EXTRA_SUFFIXES = (".js",".jsx",".ts",".tsx",".java",".c",".h",".cpp",".cc",".hpp",".cxx")


class SourceFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=3, max_length=255)
    source: str = Field(max_length=MAX_FILE, pattern=r"^[^\x00]*$")

    @field_validator("path")
    @classmethod
    def relative_python(cls, path):
        if (not path.lower().endswith((".py",*EXTRA_SUFFIXES)) or any(c in path for c in "\\:")
                or any(ord(c) < 32 for c in path)
                or any(part.casefold() in {"", ".", "..", ".git"} for part in path.split("/"))
                or path.count("/") > 40):
            raise ValueError("Expected a relative source file")
        return path


class WorkspaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repository_url: str | None = Field(None, max_length=512)
    ref: str | None = Field(None, max_length=256)
    files: list[SourceFile] | None = Field(None, min_length=1, max_length=500)
    experimental: bool = False
    polyglot: bool = False
    include_source: bool = False

    @model_validator(mode="after")
    def one_origin(self):
        if (self.repository_url is None) == (self.files is None):
            raise ValueError("Choose a single input")
        if self.files:
            if not self.polyglot and any(f.path.lower().endswith(EXTRA_SUFFIXES) for f in self.files):
                raise ValueError("Enable polyglot analysis for additional languages")
            if self.ref is not None or len({f.path.casefold() for f in self.files}) != len(self.files):
                raise ValueError("Invalid local snapshot")
        else:
            try:
                normalize_github_url(self.repository_url)
                validate_reference(self.ref)
            except RepositoryValidationError as exc:
                raise ValueError("Invalid GitHub repository or reference") from exc
        return self


class WorkspaceReport(BaseModel):
    sources: dict[str,str] = Field(default_factory=dict)
    languages: dict[str,int] = Field(default_factory=dict)
    references: list[dict] = Field(default_factory=list)
    origin: str
    repository: dict
    metrics: dict
    files: list[dict]
    nodes: list[dict]
    edges: list[dict]
    truncation: list[str]
    resolutions: dict
    quality: RepositoryQualityResponse
    ml: dict
    duration_ms: int


def ingest(request: WorkspaceRequest, callback, config_callback=None, language_callback=None):
    options = dict(max_files=500, max_file_size=MAX_FILE, max_total_size=MAX_BYTES,
                   max_workers=2, analysis_timeout=120, file_analysis_callback=callback,
                   config_callback=config_callback, language_callback=language_callback,
                   extra_suffixes=EXTRA_SUFFIXES if request.polyglot else ())
    if request.files is None:
        url, owner, name = normalize_github_url(request.repository_url)
        # Discovery must be identical before and after Save & index. Only the
        # indexing pass captures README contents for retrieval.
        return analyze_repository(url, owner, name, validate_reference(request.ref), include_readme=True, **options)

    # Keep browser contents in memory. Numeric discovery paths are metadata only.
    files = sorted(request.files, key=lambda f: f.path)
    digest = sha256()
    total = 0
    for item in files:
        data = item.source.encode()
        total += len(data)
        if len(data) > MAX_FILE or total > MAX_BYTES:
            raise RepositoryResourceError
        digest.update(item.path.encode() + b"\0" + sha256(data).digest())

    def local_checkout(url, owner, name, ref, root: Path, **kwargs):
        root.mkdir()
        return RepositoryInfo(owner, name, url, None, None, None, digest.hexdigest())

    def local_files(root: Path, **kwargs):
        entries = []
        for index, item in enumerate(files):
            dest = root / str(index)
            data = item.source.encode()
            kind = ("test" if _is_test_file(item.path) else "python") if item.path.lower().endswith(".py") else "config"
            if item.path.lower().endswith(EXTRA_SUFFIXES):
                kind = "language"
            entries.append(DiscoveredFile(item.path, dest, kind, len(data), sha256(data).hexdigest()))
        return DiscoveryResult(entries, [], _build_directory_tree(f.path for f in files), total)

    return analyze_repository("", "local", "snapshot", None, git_runner=local_checkout,
                              discovery_runner=local_files, local_sources={f.path:f.source for f in files},
                              **options)


class WorkspaceBodyLimit:
    """Bound JSON before parsing even for streamed uploads."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or (scope["path"] not in {"/workspace","/analyze","/predict/defects"}
                and not scope["path"].startswith(("/ai/","/analyze/","/ml/"))):
            return await self.app(scope, receive, send)
        from starlette.responses import JSONResponse
        original_send = send

        async def private_send(message):
            if message["type"] == "http.response.start":
                headers = [(k,v) for k,v in message["headers"] if k.lower() != b"cache-control"]
                headers.extend([(b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff")])
                message = {**message, "headers": headers}
            await original_send(message)

        send = private_send
        limit = 32_000 if scope["path"].startswith("/ai/") and scope["path"]!="/ai/index" else 12_000_000
        data = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if len(data) + len(message["body"]) > limit:
                return await JSONResponse({"detail": {"code": "upload_too_large"}}, 413)(scope, receive, send)
            data.extend(message["body"])
            if not message.get("more_body"):
                break

        async def replay():
            nonlocal data
            if data is None:
                return await receive()
            body, data = bytes(data), None
            return {"type": "http.request", "body": body}

        return await self.app(scope, replay, send)


def research(files):
    model = registry.load()
    ranked = []
    for file in files:
        quality = file.get("quality_analysis", {})
        if (quality.get("status") != "success" or quality["ast_node_count"] > features.MAX_NODES
                or file["size"] > features.MAX_BYTES or file["statistics"]["code_lines"] < 1):
            continue
        values = features.validate(features.from_quality(file, quality)["features"])
        ranked.append((registry.score(model, values), file["path"], values))
    rows = []
    for score, path, values in sorted(ranked, key=lambda x: (-x[0], x[1]))[:50]:
        filled = [v if v is not None else m for v, m in zip(values, model["median"])]
        _, factors = explain(lambda x: registry.score(model, x), filled, model["median"])
        outside = [k for k, v, lo, hi in zip(features.NAMES, filled, model["low"], model["high"])
                   if not lo <= v <= hi]
        rows.append(dict(path=path, score=score, factors=factors[:3], outside=outside))
    version = model["report"]["model_version"]
    return dict(status="experimental", version=version, threshold=model["threshold"],
                alternate=LOWER_FP_THRESHOLD if version == REFERENCE_VERSION else None,
                limitations=LIMITATIONS, scored=len(ranked), rows=rows)


def analyze(request, collector=None):
    from .assistant.chunks import clean
    from .polyglot import LanguagePass
    extra = LanguagePass(collector,request.include_source)
    sources = {}
    start = time.monotonic()
    thresholds = QualityThresholds()

    def inspect(source, tree, analysis, path):
        if request.include_source:
            sources[path] = "\n".join(clean(source))
        if collector is not None:
            collector.python(path, source, tree, analysis)
        return analyze_file_quality(source, tree, path, thresholds, QUALITY_CATEGORIES,
                                    timeout_seconds=8, max_ast_nodes=100_000)

    if request.polyglot:
        result = ingest(request,inspect,collector.document if collector else None,extra.read)
    else:
        result = (ingest(request, inspect, collector.document) if collector is not None
                  else ingest(request, inspect))
    files = result["files"]
    if not result["metrics"]["successful_files"] and not extra.success:
        if extra.files:
            raise HTTPException(422,"No source parsed. Check syntax and language extensions.")
        if files:
            line = files[0]["error"].get("line")
            location = f" at line {line}" if line else ""
            raise HTTPException(422, f"No files parsed. {files[0]['error']['message']}{location}")
        raise HTTPException(422, "No supported UTF-8 Python files found.")
    limits = GraphBuildLimits(max_nodes=6000, max_edges=15000, max_algorithm_nodes=1200,
                              betweenness_sample_size=32, timeout_seconds=45)
    graph, meta = build_knowledge_graph(result["repository"], files, limits)
    quality = build_repository_quality_report(result, thresholds, QUALITY_CATEGORIES,
                                              "Info", 500, 500, graph, meta, limits)
    ml = {"status": "disabled"}
    if request.experimental and not result["metrics"]["successful_files"]:
        ml["reason"] = "Scoring requires a successfully parsed Python file."
    if request.experimental and result["metrics"]["successful_files"]:
        try:
            ml = research(files)
        except registry.Unavailable:
            ml = {"status": "unavailable"}
        except Exception as error:
            logging.getLogger(__name__).warning("Scoring failed (%s)", type(error).__name__)
            ml = {"status": "error"}
    payload = redact_analysis_payload(dict(
        origin="github" if request.repository_url else "local",
        repository=result["repository"], metrics=result["metrics"], ml=ml,
        files=[dict({k: f[k] for k in ("path", "status", "error", "statistics", "kind",
                                  "candidate_internal_imports", "candidate_external_imports")},hash=f.get("hash"))
               for f in files],
        nodes=[dict(id=i, name=d["qualified_name"], type=d["node_type"], path=d.get("path"),
                    line=d["metadata"].get("line")) for i, d in graph.nodes(data=True)],
        edges=[dict(source=s, target=t, type=d["relationship"], line=d.get("line"))
               for s, t, d in graph.edges(data=True)],
        truncation=meta["truncation_reasons"], resolutions=meta["reference_counts"],
    ))
    payload["quality"] = quality
    payload["sources"] = redact_analysis_payload(sources)
    extra.merge(payload)
    for edge in payload["edges"]:
        edge.setdefault("confidence","static")
    seen_edges = {}
    for edge in payload["edges"]:
        key = (edge["source"],edge["type"],edge["target"],edge.get("line"))
        seen_edges[key] = seen_edges.get(key,0)+1
        edge["id"] = sha256(repr((key,seen_edges[key])).encode()).hexdigest()[:24]
    for finding in quality["findings"]:
        finding.setdefault("provenance",[])
    payload["duration_ms"] = round((time.monotonic() - start) * 1000)
    return payload


@router.post("/workspace", response_model=WorkspaceReport)
def workspace(request: WorkspaceRequest) -> dict:
    return checked_analysis(request)


def checked_analysis(request, collector=None):
    try:
        return analyze(request, collector)
    except RepositoryResourceError:
        raise HTTPException(413, "Snapshot exceeds the workspace size or file limit.") from None
    except (RepositoryTimeoutError, GraphAnalysisTimeoutError, QualityAnalysisTimeoutError):
        raise HTTPException(504, "Analysis timed out. Try a smaller folder.") from None
    except RepositoryValidationError:
        raise HTTPException(422, "Check the public GitHub URL and reference.") from None
    except RepositoryError:
        raise HTTPException(502, "Cannot fetch repository. Check its visibility, reference and network.") from None
    except (UnicodeError, RecursionError):
        raise HTTPException(422, "Unsupported encoding or nesting depth.") from None
