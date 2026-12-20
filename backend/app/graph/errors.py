"""Errors raised while building or analyzing a repository knowledge graph."""


class GraphAnalysisError(Exception):
    """Base error for an unsuccessful graph analysis."""


class GraphAnalysisTimeoutError(GraphAnalysisError):
    """Raised when bounded graph processing exceeds its time allowance."""
