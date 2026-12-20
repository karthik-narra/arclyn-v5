"""Domain errors for bounded quality analysis."""


class QualityAnalysisError(Exception):
    """Base error for quality analysis failures."""


class QualityAnalysisTimeoutError(QualityAnalysisError):
    """Raised when quality analysis exceeds its configured time budget."""


class QualityAnalysisResourceError(QualityAnalysisError):
    """Raised when source exceeds an AST analysis resource limit."""
