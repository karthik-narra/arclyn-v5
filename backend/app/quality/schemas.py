"""Validated API request and response models for quality analysis."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..graph.schemas import GraphAnalysisRequest
from .models import QualityThresholds

QualityCategory = Literal["quality", "bug", "security", "duplicates", "graph"]
SeverityLevel = Literal["Critical", "High", "Medium", "Low", "Info"]
ConfidenceLevel = Literal["High", "Medium", "Low"]


class QualityThresholdRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_cyclomatic_complexity: int = Field(default=10, ge=1, le=500)
    max_cognitive_complexity: int = Field(default=15, ge=0, le=500)
    max_function_lines: int = Field(default=50, ge=1, le=10_000)
    max_parameters: int = Field(default=5, ge=0, le=100)
    max_nesting_depth: int = Field(default=4, ge=0, le=100)
    max_class_methods: int = Field(default=20, ge=1, le=10_000)
    max_class_lines: int = Field(default=500, ge=1, le=100_000)
    min_duplicate_lines: int = Field(
        default=6,
        ge=1,
        le=10_000,
        description="Minimum duplicate size: function span lines plus top-level body statement count.",
    )
    max_module_dependencies: int = Field(default=10, ge=1, le=50_000)
    max_incoming_dependencies: int = Field(default=20, ge=1, le=50_000)
    min_maintainability_index: float = Field(default=20.0, ge=0.0, le=100.0)

    def to_thresholds(self) -> QualityThresholds:
        return QualityThresholds(**self.model_dump())


class QualityOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    categories: list[QualityCategory] = Field(
        default_factory=lambda: ["quality", "bug", "security", "duplicates", "graph"],
        min_length=1,
        max_length=5,
    )
    minimum_severity: SeverityLevel = "Info"
    thresholds: QualityThresholdRequest = Field(default_factory=QualityThresholdRequest)
    quality_timeout_seconds: int = Field(default=120, ge=1, le=600)
    max_ast_nodes: int = Field(default=250_000, ge=1_000, le=1_000_000)
    max_findings: int = Field(default=500, ge=1, le=5_000)
    max_file_reports: int = Field(default=500, ge=1, le=5_000)

    @field_validator("categories")
    @classmethod
    def categories_must_be_unique(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("categories must not contain duplicates")
        return values


class QualityRepositoryRequest(GraphAnalysisRequest, QualityOptions):
    query: None = None
    max_ast_nodes: int = Field(default=250_000, ge=1_000, le=1_000_000)


class QualitySourceRequest(QualityOptions):
    source_code: str = Field(min_length=1, max_length=1_000_000)
    filename: str = Field(default="source.py", min_length=1, max_length=255)
    max_ast_nodes: int = Field(default=100_000, ge=1_000, le=500_000)
    quality_timeout_seconds: int = Field(default=30, ge=1, le=300)

    @field_validator("source_code")
    @classmethod
    def source_must_contain_non_whitespace(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source_code must contain non-whitespace characters")
        return value

    @field_validator("filename")
    @classmethod
    def filename_must_be_repository_relative(cls, value: str) -> str:
        normalized = value.replace("\\", "/")
        if (
            normalized.startswith("/")
            or ":" in normalized
            or any(part in {"", ".", ".."} for part in normalized.split("/"))
            or any(ord(char) < 32 for char in normalized)
        ):
            raise ValueError("filename must be a normalized repository-relative path")
        return normalized


class QualityFindingResponse(BaseModel):
    issue_id: str
    rule_id: str
    category: str
    severity: SeverityLevel
    confidence: ConfidenceLevel
    file_path: str
    start_line: int
    end_line: int
    related_symbol: str | None
    explanation: str
    evidence: str
    remediation: str
    cwe: str | None
    detection_method: str
    provenance: list[str] = Field(default_factory=list)


class SourceQualityResponse(BaseModel):
    file_path: str
    file_metrics: dict[str, Any] | None
    findings: list[QualityFindingResponse]
    duplicate_groups: list[dict[str, Any]]
    analysis_coverage: dict[str, Any]
    analysis_duration_ms: float


class RepositoryQualityResponse(BaseModel):
    repository: dict[str, Any]
    analysis: dict[str, Any]
    metrics: dict[str, Any]
    findings: list[QualityFindingResponse]
    security_findings: list[QualityFindingResponse]
    security_findings_truncated: bool
    complexity: dict[str, Any]
    duplicate_groups: list[dict[str, Any]]
    duplicate_groups_truncated: bool
    graph_analysis: dict[str, Any]
    graph_metrics: dict[str, Any] | None
    file_metrics: list[dict[str, Any]]
    file_metrics_truncated: bool
    analysis_coverage: dict[str, Any]
    skipped_files: list[dict[str, Any]]
    skipped_files_truncated: bool
    analyzer_errors: list[dict[str, Any]]
    analyzer_errors_truncated: bool
    report_duration_ms: float
    filters: dict[str, Any]
