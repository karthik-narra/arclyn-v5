"""One immutable feature contract for offline and online Python snapshots."""
import ast
import math
from hashlib import sha256

from ..quality.engine import analyze_file_quality
from ..quality.models import QualityThresholds

VERSION = "python-file-v1"
NAMES = (
    "code_lines", "functions", "methods", "classes", "parameters", "imports",
    "calls", "cyclomatic_sum", "cyclomatic_max", "cognitive_sum",
    "nesting_max", "maintainability", "duplicate_bodies",
)
MAX_BYTES = 100_000
MAX_NODES = 30_000


def validate(features):
    if set(features) != set(NAMES) or any(
        type(v) not in (int, float) or not math.isfinite(v) or v < 0
        for v in features.values() if v is not None
    ):
        raise ValueError("Invalid or unexpected training feature")
    return [features[name] for name in NAMES]


def extract(source: str, tree: ast.Module, analysis: dict, path: str) -> dict:
    """Repository callback. Never retain source, rule findings or literal values."""
    if len(source.encode()) > MAX_BYTES:
        return {"reason": "source_size"}
    if analysis["statistics"]["code_lines"] < 1:
        return {"reason": "no_code"}
    result = analyze_file_quality(source, tree, path, QualityThresholds(),
                                  {"quality", "duplicates"}, timeout_seconds=8,
                                  max_ast_nodes=MAX_NODES)
    if result["status"] != "success":
        return {"reason": "incomplete_quality"}
    return from_quality(analysis, result)


def from_quality(analysis, result):
    """Use already computed default metrics after checking v1 eligibility."""
    functions = result["file_metrics"]["functions"]
    stats = analysis["statistics"]
    values = {key: stats[key] for key in ("code_lines", "functions", "methods",
                                          "classes", "parameters", "calls")}
    values.update(
        imports=stats["import_statements"],
        cyclomatic_sum=sum(f["cyclomatic_complexity"] for f in functions),
        cyclomatic_max=max((f["cyclomatic_complexity"] for f in functions), default=0),
        cognitive_sum=sum(f["cognitive_complexity"] for f in functions),
        nesting_max=max((f["max_nesting_depth"] for f in functions), default=0),
        maintainability=result["file_metrics"]["maintainability_index"],
        duplicate_bodies=sum(g["member_count"] - 1 for g in result["duplicate_groups"]),
    )
    validate(values)
    return {"features": values}


def fingerprint(tree):
    return sha256(ast.dump(tree, include_attributes=False).encode()).hexdigest()


def graph_context(graph, truncated: bool):
    """Only complete module dependency projections have comparable degrees."""
    if truncated:
        return {}
    modules = {n: d["path"] for n, d in graph.nodes(data=True) if d["node_type"] == "Module"}
    incoming = {n: set() for n in modules}
    outgoing = {n: set() for n in modules}
    for src, dst, edge in graph.edges(data=True):
        if (src != dst and src in modules and dst in modules
                and edge["relationship"] == "DEPENDS_ON"):
            incoming[dst].add(src)
            outgoing[src].add(dst)
    return {
        path: {
            "in_degree": len(incoming[n]), "out_degree": len(outgoing[n]),
            "coupling": len(incoming[n] | outgoing[n]),
            "degree_centrality": (len(incoming[n]) + len(outgoing[n])) / max(1, len(modules) - 1),
        } for n, path in modules.items()
    }
