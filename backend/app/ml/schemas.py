"""Validated public ML contract."""
from typing import Literal

from pydantic import BaseModel, Field

from ..api.schemas import RepositoryAnalysisRequest

OperatingPoint = Literal["original", "lower_false_positives"]


class PredictionRequest(RepositoryAnalysisRequest):
    operating_point: OperatingPoint = "original"
    max_files: int = Field(default=500, ge=1, le=2000)
    max_workers: int = Field(default=2, ge=1, le=4)
    max_total_size: int = Field(default=20_000_000, ge=1, le=100_000_000)
    max_graph_nodes: int = Field(default=10000, ge=1, le=20000)
    max_graph_edges: int = Field(default=25000, ge=1, le=50000)
    graph_timeout_seconds: int = Field(default=45, ge=1, le=120)
    max_predictions: int = Field(default=100, ge=1, le=300)


class Factor(BaseModel):
    feature: str
    value: float
    contribution: float


class Prediction(BaseModel):
    file_path: str
    model_version: str
    predicted_class: Literal[0, 1]
    score: float = Field(ge=0, le=1)
    calibrated_probability: None = None
    reference_score: float
    explanations: list[Factor]
    missing_features: list[str]
    warnings: list[str]
    graph_context: dict[str, float | int] | None


class ModelInfo(BaseModel):
    model_version: str
    family: str
    status: Literal["experimental"]
    trained_at: str
    dataset_sha256: str
    schema_version: str
    features: list[str]
    threshold: float
    limitations: list[str]


class MetricReport(BaseModel):
    model_version: str
    comparison: dict[str, dict]
    global_importance: list[dict]
    partitions: dict[str, dict]


class PredictionReport(BaseModel):
    operating_point: OperatingPoint
    status: Literal["experimental"]
    model_version: str
    commit_sha: str
    threshold: float
    limitations: list[str]
    graph_status: str
    graph_limits_reached: list[str]
    analyzed_files: int
    scored_files: int
    skipped_files: int
    unsupported: dict[str, int]
    predictions_truncated: bool
    predictions: list[Prediction]
    duration_ms: float
