"""HTTP endpoints for source and repository analysis."""

import ast
import time
from typing import Any
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..analyzer.parser import analyze_source
from ..repository import (
    RepositoryError,
    RepositoryResourceError,
    RepositoryTimeoutError,
    RepositoryValidationError,
    normalize_github_url,
    validate_reference,
)
from ..graph.algorithms import analyze_graph as analyze_graph_metrics
from ..graph.builder import GraphBuildLimits, build_knowledge_graph
from ..graph.errors import GraphAnalysisTimeoutError
from ..graph.queries import execute_query
from ..graph.schemas import GraphAnalysisRequest, GraphAnalysisResponse
from ..quality.engine import analyze_file_quality, analyze_source_quality
from ..quality.errors import QualityAnalysisTimeoutError
from ..quality.report import build_repository_quality_report
from ..quality.schemas import (
    QualityRepositoryRequest,
    QualitySourceRequest,
    RepositoryQualityResponse,
    SourceQualityResponse,
)
from ..redaction import redact_analysis_payload
from ..repository_analysis import analyze_repository
from .schemas import RepositoryAnalysisRequest, RepositoryAnalysisResponse

router = APIRouter()
logger = logging.getLogger(__name__)


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_code: str = Field(min_length=1, max_length=1_000_000)
    filename: str = Field(default="<string>", min_length=1, max_length=255)

    @field_validator("source_code")
    @classmethod
    def source_must_contain_non_whitespace(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source_code must contain non-whitespace characters")
        return value


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/analyze")
def analyze(request: AnalyzeRequest) -> dict[str, Any]:
    try:
        return redact_analysis_payload(
            analyze_source(request.source_code, request.filename)
        )
    except SyntaxError as error:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Invalid Python syntax.",
                "code": "invalid_python_source",
                "line": error.lineno,
                "column": error.offset,
                "end_line": error.end_lineno,
                "end_column": error.end_offset,
            },
        ) from error
    except (ValueError, RecursionError, UnicodeError) as error:
        raise HTTPException(
            status_code=422,
            detail={"message": "Python source could not be parsed safely.", "code": "source_parse_error"},
        ) from error


@router.post("/analyze/repository", response_model=RepositoryAnalysisResponse)
def analyze_repository_endpoint(request: RepositoryAnalysisRequest) -> dict[str, Any]:
    try:
        normalized_url, owner, name = normalize_github_url(request.repository_url)
        reference = request.ref or request.branch or request.tag or request.commit
        if reference is not None:
            reference = validate_reference(reference)
        return redact_analysis_payload(
            analyze_repository(
                normalized_url,
                owner,
                name,
                reference,
                ignore_patterns=request.ignore_patterns,
                max_file_size=request.max_file_size,
                max_files=request.max_files,
                max_total_size=request.max_total_size,
                max_workers=request.max_workers,
                clone_timeout=request.clone_timeout_seconds,
                analysis_timeout=request.analysis_timeout_seconds,
            )
        )
    except RepositoryResourceError as error:
        raise HTTPException(
            status_code=413,
            detail={"message": "Repository resource limit exceeded.", "code": "repository_resource_limit"},
        ) from error
    except RepositoryTimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail={"message": "Repository operation timed out.", "code": "repository_timeout"},
        ) from error
    except RepositoryValidationError as error:
        raise HTTPException(
            status_code=422,
            detail={"message": str(error), "code": "repository_validation_error"},
        ) from error
    except RepositoryError as error:
        raise HTTPException(
            status_code=502,
            detail={"message": "Repository could not be ingested.", "code": "repository_ingestion_error"},
        ) from error
@router.post("/analyze/graph", response_model=GraphAnalysisResponse)
def analyze_graph_endpoint(request: GraphAnalysisRequest) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        normalized_url, owner, name = normalize_github_url(request.repository_url)
        reference = request.ref or request.branch or request.tag or request.commit
        if reference is not None:
            reference = validate_reference(reference)
        analysis = analyze_repository(
            normalized_url,
            owner,
            name,
            reference,
            ignore_patterns=request.ignore_patterns,
            max_file_size=request.max_file_size,
            max_files=request.max_files,
            max_total_size=request.max_total_size,
            max_workers=request.max_workers,
            clone_timeout=request.clone_timeout_seconds,
            analysis_timeout=request.analysis_timeout_seconds,
        )
        limits = GraphBuildLimits(
            max_nodes=request.max_graph_nodes,
            max_edges=request.max_graph_edges,
            max_algorithm_nodes=request.max_algorithm_nodes,
            betweenness_sample_size=request.betweenness_sample_size,
            max_diagnostics=request.max_resolution_diagnostics,
            timeout_seconds=request.graph_timeout_seconds,
        )
        graph, graph_metadata = build_knowledge_graph(
            analysis["repository"],
            analysis["files"],
            limits,
        )
        metrics = analyze_graph_metrics(
            graph,
            graph_metadata["reference_counts"],
            limits,
        )
        nodes = [
            {
                "id": node_id,
                "qualified_name": data["qualified_name"],
                "node_type": data["node_type"],
                "path": data.get("path"),
                "metadata": data.get("metadata", {}),
            }
            for node_id, data in sorted(
                graph.nodes(data=True),
                key=lambda pair: (pair[1]["qualified_name"], pair[1]["node_type"], pair[0]),
            )
        ]
        edges = [
            {
                "id": data["id"],
                "source": source,
                "target": target,
                "relationship": data["relationship"],
                "resolution_status": data.get("resolution_status"),
                "evidence": data.get("evidence"),
                "strategy": data.get("strategy"),
                "metadata": {
                    key: value
                    for key, value in data.items()
                    if key not in {
                        "id",
                        "relationship",
                        "resolution_status",
                        "evidence",
                        "strategy",
                    }
                },
            }
            for source, target, _, data in sorted(
                graph.edges(keys=True, data=True),
                key=lambda edge: (edge[3]["id"], edge[0], edge[1]),
            )
        ]
        query_result = (
            execute_query(graph, request.query.model_dump())
            if request.query is not None
            else None
        )
        metrics["analysis_duration_ms"] = round(
            (time.perf_counter() - started) * 1000,
            3,
        )
        return redact_analysis_payload({
            "repository": analysis["repository"],
            "graph": {
                "directed": True,
                "multigraph": True,
                "nodes": nodes,
                "edges": edges,
                "truncated": bool(graph_metadata["truncation_reasons"]),
                "truncation_reasons": graph_metadata["truncation_reasons"],
            },
            "metrics": metrics,
            "resolution_diagnostics": graph_metadata["resolution_diagnostics"],
            "diagnostics_truncated": graph_metadata["diagnostics_truncated"],
            "query_result": query_result,
        })
    except RepositoryResourceError as error:
        raise HTTPException(
            status_code=413,
            detail={"message": "Repository resource limit exceeded.", "code": "repository_resource_limit"},
        ) from error
    except RepositoryTimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail={"message": "Repository operation timed out.", "code": "repository_timeout"},
        ) from error
    except RepositoryValidationError as error:
        raise HTTPException(
            status_code=422,
            detail={"message": str(error), "code": "repository_validation_error"},
        ) from error
    except RepositoryError as error:
        raise HTTPException(
            status_code=502,
            detail={"message": "Repository could not be ingested.", "code": "repository_ingestion_error"},
        ) from error
    except GraphAnalysisTimeoutError as error:
        logger.warning(
            "Graph analysis timed out",
            extra={"timeout_seconds": request.graph_timeout_seconds},
        )
        raise HTTPException(
            status_code=504,
            detail={"message": "Graph analysis exceeded its time limit.", "code": "graph_analysis_timeout"},
        ) from error


@router.post("/analyze/quality/source", response_model=SourceQualityResponse)
def analyze_quality_source_endpoint(request: QualitySourceRequest) -> dict[str, Any]:
    try:
        result = analyze_source_quality(
            request.source_code,
            request.filename,
            thresholds=request.thresholds.to_thresholds(),
            categories=request.categories,
            timeout_seconds=request.quality_timeout_seconds,
            max_ast_nodes=request.max_ast_nodes,
            minimum_severity=request.minimum_severity,
            max_findings=request.max_findings,
        )
    except SyntaxError as error:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Invalid Python syntax.",
                "code": "invalid_python_source",
                "line": error.lineno,
                "column": error.offset,
                "end_line": error.end_lineno,
                "end_column": error.end_offset,
            },
        ) from error
    except (ValueError, RecursionError, UnicodeError) as error:
        raise HTTPException(
            status_code=422,
            detail={"message": "Python source could not be parsed safely.", "code": "source_parse_error"},
        ) from error
    except QualityAnalysisTimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail={"message": "Source quality analysis timed out.", "code": "quality_analysis_timeout"},
        ) from error
    return redact_analysis_payload(result)


@router.post("/analyze/quality", response_model=RepositoryQualityResponse)
def analyze_quality_repository_endpoint(
    request: QualityRepositoryRequest,
) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        normalized_url, owner, name = normalize_github_url(request.repository_url)
        reference = request.ref or request.branch or request.tag or request.commit
        if reference is not None:
            reference = validate_reference(reference)
        thresholds = request.thresholds.to_thresholds()
        categories = set(request.categories)

        def file_quality_callback(
            source: str,
            tree: ast.Module,
            _analysis: dict[str, Any],
            path: str,
        ) -> dict[str, Any]:
            return analyze_file_quality(
                source,
                tree,
                path,
                thresholds,
                categories,
                timeout_seconds=request.quality_timeout_seconds,
                max_ast_nodes=request.max_ast_nodes,
            )

        repository_result = analyze_repository(
            normalized_url,
            owner,
            name,
            reference,
            ignore_patterns=request.ignore_patterns,
            max_file_size=request.max_file_size,
            max_files=request.max_files,
            max_total_size=request.max_total_size,
            max_workers=request.max_workers,
            clone_timeout=request.clone_timeout_seconds,
            analysis_timeout=request.analysis_timeout_seconds,
            file_analysis_callback=file_quality_callback,
        )
        graph = None
        graph_metadata = None
        graph_limits = None
        if "graph" in categories:
            graph_limits = GraphBuildLimits(
                max_nodes=request.max_graph_nodes,
                max_edges=request.max_graph_edges,
                max_algorithm_nodes=request.max_algorithm_nodes,
                betweenness_sample_size=request.betweenness_sample_size,
                max_diagnostics=request.max_resolution_diagnostics,
                timeout_seconds=request.graph_timeout_seconds,
            )
            graph, graph_metadata = build_knowledge_graph(
                repository_result["repository"],
                repository_result["files"],
                graph_limits,
            )
        report = build_repository_quality_report(
            repository_result,
            thresholds,
            categories,
            request.minimum_severity,
            request.max_findings,
            request.max_file_reports,
            graph,
            graph_metadata,
            graph_limits,
        )
        report["metrics"]["analysis_duration_ms"] = round(
            (time.perf_counter() - started) * 1000,
            3,
        )
        return report
    except RepositoryResourceError as error:
        raise HTTPException(
            status_code=413,
            detail={"message": "Repository resource limit exceeded.", "code": "repository_resource_limit"},
        ) from error
    except RepositoryTimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail={"message": "Repository operation timed out.", "code": "repository_timeout"},
        ) from error
    except QualityAnalysisTimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail={"message": "Quality analysis timed out.", "code": "quality_analysis_timeout"},
        ) from error
    except GraphAnalysisTimeoutError as error:
        raise HTTPException(
            status_code=504,
            detail={"message": "Quality graph analysis timed out.", "code": "graph_analysis_timeout"},
        ) from error
    except RepositoryValidationError as error:
        raise HTTPException(
            status_code=422,
            detail={"message": str(error), "code": "repository_validation_error"},
        ) from error
    except RepositoryError as error:
        raise HTTPException(
            status_code=502,
            detail={"message": "Repository could not be ingested.", "code": "repository_ingestion_error"},
        ) from error
