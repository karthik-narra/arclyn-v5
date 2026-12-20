"""Stable graph identifiers and qualified-name helpers."""

from __future__ import annotations

import hashlib
from typing import Any


def stable_graph_id(
    repository: dict[str, Any],
    node_type: str,
    path: str | None,
    name: str,
) -> str:
    """Return a deterministic identifier scoped to a repository revision."""
    payload = "\0".join(
        [
            str(repository.get("owner", "")),
            str(repository.get("name", "")),
            str(repository.get("commit_sha", "")),
            node_type,
            path or "",
            name,
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def qualified_name(module: str, name: str) -> str:
    """Join module and local qualified name without adding empty components."""
    return f"{module}.{name}" if module and name else module or name
