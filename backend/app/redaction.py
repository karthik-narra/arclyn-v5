"""Redact common credential forms from API payloads and analyzer output."""

from __future__ import annotations

import re
from typing import Any


_SENSITIVE_NAME_RE = re.compile(
    r"(?i)(password|passwd|passphrase|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|credential)"
)
_SECRET_ASSIGNMENT_RE = re.compile(
    r"""(?i)(\b(?:[a-z0-9]+[_-]){0,8}(?:password|passwd|passphrase|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|credential)\b['"]?\s*[:=]\s*)"""
    r"""(?P<value>'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|[^\s,;]+)"""
)
_BEARER_RE = re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/-]+=*")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_TOKEN_RE = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"AKIA[A-Z0-9]{16}|sk-(?:live_|test_)?[A-Za-z0-9_-]{20,}|"
    r"xox[baprs]-[A-Za-z0-9-]{10,}|AIza[A-Za-z0-9_-]{30,})\b"
)
_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----",
    re.IGNORECASE | re.DOTALL,
)


def redact_sensitive_text(value: str) -> str:
    """Redact common credential assignments, tokens, and private-key blocks."""

    def replace_assignment(match: re.Match[str]) -> str:
        raw_value = match.group("value")
        quote = raw_value[0] if raw_value.startswith(("'", '"')) else ""
        closing_quote = quote if quote and raw_value.endswith(quote) else ""
        return f"{match.group(1)}{quote}[REDACTED]{closing_quote}"

    if not value.isascii():
        value = value.encode("utf-8", errors="replace").decode("utf-8")
    value = _PRIVATE_KEY_RE.sub("[REDACTED_PRIVATE_KEY]", value)
    value = _BEARER_RE.sub(r"\1[REDACTED]", value)
    value = _SECRET_ASSIGNMENT_RE.sub(replace_assignment, value)
    value = _JWT_RE.sub("[REDACTED_JWT]", value)
    value = _TOKEN_RE.sub("[REDACTED_TOKEN]", value)
    return value


def redact_analysis_payload(value: Any) -> Any:
    """Return a redacted copy of nested analysis data without changing inputs."""
    if isinstance(value, str):
        return redact_sensitive_text(value)
    if isinstance(value, list):
        return [redact_analysis_payload(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_analysis_payload(item) for item in value)
    if isinstance(value, dict):
        sensitive_parameter = (
            isinstance(value.get("name"), str)
            and _SENSITIVE_NAME_RE.search(value["name"])
            and value.get("default") is not None
        )
        result = {}
        for key, item in value.items():
            safe_key = redact_sensitive_text(key) if isinstance(key, str) else key
            if safe_key in result:
                suffix = len(result)
                while f"{safe_key}#{suffix}" in result:
                    suffix += 1
                safe_key = f"{safe_key}#{suffix}"
            result[safe_key] = (
                "[REDACTED]"
                if key == "default" and sensitive_parameter
                else redact_analysis_payload(item)
            )
        return result
    return value
