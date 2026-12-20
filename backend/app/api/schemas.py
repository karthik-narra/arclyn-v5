"""Pydantic request and response schemas for repository analysis."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..repository import (
    COMMIT_RE,
    RepositoryValidationError,
    compile_ignore_patterns,
    normalize_github_url,
    validate_reference,
)


class RepositoryAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repository_url: str = Field(min_length=1, max_length=2048)
    ref: str | None = Field(default=None, min_length=1, max_length=256)
    branch: str | None = Field(default=None, min_length=1, max_length=256)
    tag: str | None = Field(default=None, min_length=1, max_length=256)
    commit: str | None = Field(default=None, min_length=7, max_length=40)
    ignore_patterns: list[str] = Field(default_factory=list, max_length=100)
    max_file_size: int = Field(default=2_000_000, ge=1, le=10_000_000)
    max_files: int = Field(default=5_000, ge=1, le=50_000)
    max_total_size: int = Field(default=100_000_000, ge=1, le=1_000_000_000)
    max_workers: int = Field(default=4, ge=1, le=16)
    clone_timeout_seconds: int = Field(default=60, ge=1, le=600)
    analysis_timeout_seconds: int = Field(default=300, ge=1, le=3600)

    @model_validator(mode="after")
    def one_reference_only(self) -> "RepositoryAnalysisRequest":
        selected = [
            value
            for value in (self.ref, self.branch, self.tag, self.commit)
            if value is not None
        ]
        if len(selected) > 1:
            raise ValueError("provide only one of ref, branch, tag, or commit")
        if self.commit is not None and not COMMIT_RE.fullmatch(self.commit):
            raise ValueError("commit must contain 7 to 40 hexadecimal characters")
        return self

    @field_validator("repository_url")
    @classmethod
    def repository_url_must_be_public_github(cls, value: str) -> str:
        try:
            normalized, _, _ = normalize_github_url(value)
        except RepositoryValidationError as error:
            raise ValueError(str(error)) from error
        return normalized

    @field_validator("ref", "branch", "tag", "commit")
    @classmethod
    def reference_must_be_safe(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return validate_reference(value)
        except RepositoryValidationError as error:
            raise ValueError(str(error)) from error

    @field_validator("ignore_patterns")
    @classmethod
    def ignore_patterns_must_be_safe(cls, values: list[str]) -> list[str]:
        for pattern in values:
            if not pattern or len(pattern) > 512:
                raise ValueError("ignore_patterns contains an invalid pattern")
            if "\x00" in pattern or "\n" in pattern or "\r" in pattern:
                raise ValueError("ignore_patterns contains control characters")
        try:
            compile_ignore_patterns(values)
        except RepositoryValidationError as error:
            raise ValueError(str(error)) from error
        return values


class RepositoryIdentity(BaseModel):
    model_config = ConfigDict(extra="allow")

    owner: str
    name: str
    url: str
    branch: str | None = None
    tag: str | None = None
    requested_ref: str | None = None
    commit_sha: str


class AnalysisTiming(BaseModel):
    started_at: str
    completed_at: str
    duration_ms: float


class RepositoryMetrics(BaseModel):
    model_config = ConfigDict(extra="allow")

    total_files: int = Field(
        description=(
            "Files returned by discovery: analyzed Python files, configuration "
            "files, and individually recorded skipped files. Files inside "
            "ignored directories are not traversed or counted."
        )
    )
    analyzed_python_files: int = Field(
        description=(
            "Python source and test files submitted to AST analysis; this count "
            "includes files that later fail analysis."
        )
    )
    configuration_files: int = Field(
        description="Recognized configuration files discovered but not AST analyzed."
    )
    total_lines_of_code: int
    functions: int
    methods: int
    classes: int
    imports: int
    function_calls: int
    source_files: int
    test_files: int
    successful_files: int = Field(
        description="Python files that completed AST analysis successfully."
    )
    skipped_files: int = Field(
        description="Files explicitly recorded as skipped during discovery."
    )
    failed_files: int = Field(
        description="Python files that were attempted but failed; subset of analyzed_python_files."
    )


class RepositoryAnalysisResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    repository: RepositoryIdentity
    analysis: AnalysisTiming
    directory_tree: dict[str, Any]
    metrics: RepositoryMetrics
    largest_python_files: list[dict[str, Any]]
    files: list[dict[str, Any]]
    skipped: list[dict[str, Any]]
