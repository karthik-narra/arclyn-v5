"""Shared finding, threshold, timeout, and redaction primitives."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from ..redaction import redact_sensitive_text
from .errors import QualityAnalysisTimeoutError

Severity = Literal["Critical", "High", "Medium", "Low", "Info"]
Confidence = Literal["High", "Medium", "Low"]
SEVERITY_ORDER = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3, "Info": 4}

@dataclass(frozen=True)
class QualityThresholds:
    """Source thresholds; duplicate size combines span lines and top-level statements."""

    max_cyclomatic_complexity: int = 10
    max_cognitive_complexity: int = 15
    max_function_lines: int = 50
    max_parameters: int = 5
    max_nesting_depth: int = 4
    max_class_methods: int = 20
    max_class_lines: int = 500
    min_duplicate_lines: int = 6
    max_module_dependencies: int = 10
    max_incoming_dependencies: int = 20
    min_maintainability_index: float = 20.0


@dataclass
class AnalysisBudget:
    timeout_seconds: int
    started_at: float = field(default_factory=time.monotonic)
    operations: int = 0

    def check(self, force: bool = False) -> None:
        self.operations += 1
        if force or self.operations % 256 == 0:
            if time.monotonic() - self.started_at >= self.timeout_seconds:
                raise QualityAnalysisTimeoutError("Quality analysis exceeded its time limit")


@dataclass
class Finding:
    rule_id: str
    category: str
    severity: Severity
    confidence: Confidence
    file_path: str
    start_line: int
    end_line: int
    related_symbol: str | None
    explanation: str
    evidence: str
    remediation: str
    cwe: str | None
    detection_method: str
    provenance: list[str] = field(default_factory=list)
    issue_id: str = ""

    def __post_init__(self) -> None:
        self.file_path = redact_sensitive_text(self.file_path)
        if self.related_symbol is not None:
            self.related_symbol = redact_sensitive_text(self.related_symbol)
        self.explanation = redact_sensitive_text(self.explanation)
        self.evidence = redact_sensitive_text(self.evidence)
        self.remediation = redact_sensitive_text(self.remediation)
        if not self.issue_id:
            key = "\0".join(
                [
                    self.rule_id,
                    self.file_path,
                    str(self.start_line),
                    str(self.end_line),
                    self.related_symbol or "",
                ]
            )
            self.issue_id = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]

    def as_dict(self) -> dict[str, Any]:
        return {
            "issue_id": self.issue_id,
            "rule_id": self.rule_id,
            "category": self.category,
            "severity": self.severity,
            "confidence": self.confidence,
            "file_path": self.file_path,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "related_symbol": self.related_symbol,
            "explanation": self.explanation,
            "evidence": redact_sensitive_text(self.evidence),
            "remediation": self.remediation,
            "cwe": self.cwe,
            "detection_method": self.detection_method,
            "provenance": sorted(set(self.provenance)),
        }


class FindingCollector:
    """Deduplicate findings by rule and source location while retaining provenance."""

    def __init__(self) -> None:
        self._findings: dict[tuple[str, str, int, int, str | None], Finding] = {}

    def add(self, finding: Finding) -> None:
        key = (
            finding.rule_id,
            finding.file_path,
            finding.start_line,
            finding.end_line,
            finding.related_symbol,
        )
        current = self._findings.get(key)
        if current is None:
            self._findings[key] = finding
            return
        current.provenance = sorted(set(current.provenance + finding.provenance))
        if SEVERITY_ORDER[finding.severity] < SEVERITY_ORDER[current.severity]:
            current.severity = finding.severity
        if finding.confidence == "High":
            current.confidence = "High"

    def values(self) -> list[Finding]:
        return sorted(
            self._findings.values(),
            key=lambda finding: (
                SEVERITY_ORDER[finding.severity],
                finding.file_path,
                finding.start_line,
                finding.rule_id,
                finding.issue_id,
            ),
        )
