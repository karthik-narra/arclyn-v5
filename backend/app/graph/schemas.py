"""Validated API schemas for graph requests and responses."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..api.schemas import RepositoryAnalysisRequest


class GraphQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal[
        "bfs",
        "dfs",
        "incoming_dependencies",
        "outgoing_dependencies",
        "shortest_path",
        "neighborhood",
    ]
    source_id: str = Field(min_length=1, max_length=128)
    target_id: str | None = Field(default=None, min_length=1, max_length=128)
    max_depth: int = Field(default=3, ge=0, le=20)
    max_results: int = Field(default=100, ge=1, le=1000)

    @model_validator(mode="after")
    def require_path_target(self) -> "GraphQueryRequest":
        if self.kind == "shortest_path" and self.target_id is None:
            raise ValueError("target_id is required for shortest_path")
        return self


class GraphAnalysisRequest(RepositoryAnalysisRequest):
    max_graph_nodes: int = Field(default=10_000, ge=1, le=50_000)
    max_graph_edges: int = Field(default=25_000, ge=1, le=100_000)
    max_algorithm_nodes: int = Field(default=3_000, ge=1, le=5_000)
    betweenness_sample_size: int = Field(default=100, ge=1, le=200)
    max_resolution_diagnostics: int = Field(default=1_000, ge=1, le=5_000)
    graph_timeout_seconds: int = Field(default=120, ge=1, le=600)
    query: GraphQueryRequest | None = None


class GraphNodeResponse(BaseModel):
    id: str
    qualified_name: str
    node_type: str
    path: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class GraphEdgeResponse(BaseModel):
    id: str
    source: str
    target: str
    relationship: str
    resolution_status: str | None = None
    evidence: str | None = None
    strategy: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class GraphDataResponse(BaseModel):
    directed: bool = True
    multigraph: bool = True
    nodes: list[GraphNodeResponse]
    edges: list[GraphEdgeResponse]
    truncated: bool
    truncation_reasons: list[str] = Field(default_factory=list)


class GraphMetricsResponse(BaseModel):
    total_nodes: int
    total_edges: int
    node_counts_by_type: dict[str, int]
    edge_counts_by_relationship: dict[str, int]
    internal_dependency_edges: int
    external_dependency_edges: int
    reference_counts: dict[str, int]
    circular_dependency_groups: list[list[str]]
    top_connected_components: list[dict[str, Any]]
    critical_component_ranking: list[dict[str, Any]]
    degree_rankings: dict[str, list[dict[str, Any]]]
    centrality_rankings: dict[str, list[dict[str, Any]]]
    graph_density: float
    component_statistics: dict[str, Any]
    algorithm_status: dict[str, Any]
    analysis_duration_ms: float
    definitions: dict[str, str]


class GraphAnalysisResponse(BaseModel):
    repository: dict[str, Any]
    graph: GraphDataResponse
    metrics: GraphMetricsResponse
    resolution_diagnostics: list[dict[str, Any]]
    diagnostics_truncated: bool = False
    query_result: dict[str, Any] | None = None
