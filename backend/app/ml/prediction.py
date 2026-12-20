"""Static repository scoring. One clone, one parse per Python file."""
import time
from collections import Counter

from ..graph.builder import GraphBuildLimits, build_knowledge_graph
from ..graph.errors import GraphAnalysisTimeoutError
from ..redaction import redact_analysis_payload
from ..repository import normalize_github_url
from ..repository_analysis import analyze_repository
from . import registry
from .explain import explain
from .features import NAMES, extract, graph_context, validate

LIMITATIONS = [
    "Research only. The validation-selected threshold produced a high false-positive rate. Avoid automated decisions.",
    "Experimental ranking for historical SZZ line labels on changed Python files.",
    "A score is uncalibrated and cannot confirm a bug. Repository snapshots may differ from training.",
    "Contributions estimate associations relative to training medians. Graph context does not affect scores.",
]


class Unsupported(Exception):
    pass


class UnsupportedOperatingPoint(Exception):
    pass


# Locked on expanded SZZ validation. Applies only to this fitted reference.
REFERENCE_VERSION = "defectors-xgboost-v1-fdb388bae9"
LOWER_FP_THRESHOLD = 0.4946379455144737


def predict(request, model):
    start = time.perf_counter()
    version = model["report"]["model_version"]
    cut = model["threshold"]
    limitations = list(LIMITATIONS)
    if request.operating_point == "lower_false_positives":
        if version != REFERENCE_VERSION or model["family"] != "xgboost":
            raise UnsupportedOperatingPoint
        cut = LOWER_FP_THRESHOLD
        limitations[0] = "Research only. This threshold missed 56 of 73 SZZ positives on the fresh holdout. Avoid automated decisions."
    url, owner, name = normalize_github_url(request.repository_url)
    result = analyze_repository(
        url, owner, name, request.ref or request.branch or request.tag or request.commit,
        ignore_patterns=request.ignore_patterns, max_file_size=request.max_file_size,
        max_files=request.max_files, max_total_size=request.max_total_size,
        max_workers=request.max_workers, clone_timeout=request.clone_timeout_seconds,
        analysis_timeout=request.analysis_timeout_seconds, file_analysis_callback=extract,
    )
    scored, unsupported = [], Counter()
    for item in result["files"]:
        data = item.get("quality_analysis", {})
        if not data.get("features"):
            unsupported[data.get("reason", "parse_failed")] += 1
            continue
        values = validate(data["features"])
        scored.append((registry.score(model, values), item["path"], values))
    if not scored:
        raise Unsupported
    limits = GraphBuildLimits(max_nodes=request.max_graph_nodes, max_edges=request.max_graph_edges,
                              timeout_seconds=request.graph_timeout_seconds, max_diagnostics=0)
    try:
        graph, meta = build_knowledge_graph(result["repository"], result["files"], limits)
        reasons = meta["truncation_reasons"]
        incomplete = bool(reasons or result["metrics"]["failed_files"])
        context = graph_context(graph, incomplete)
        status = "truncated" if reasons else "partial" if incomplete else "available"
    except GraphAnalysisTimeoutError:
        reasons, status, context = ["graph_timeout"], "timeout", {}
    predictions = []
    for value, path, features in sorted(scored, key=lambda t: (-t[0], t[1]))[:request.max_predictions]:
        missing = [k for k, x in zip(NAMES, features) if x is None]
        filled = [v if v is not None else median for v, median in zip(features, model["median"])]
        warnings = ["outside_training_range:" + key for key, x, lo, hi in
                    zip(NAMES, filled, model["low"], model["high"]) if not lo <= x <= hi]
        if path not in context:
            warnings.append("graph_context_unavailable")
        reference, factors = explain(lambda row: registry.score(model, row), filled, model["median"])
        predictions.append(dict(file_path=path, model_version=version, score=value,
                                predicted_class=int(value >= cut),
                                reference_score=reference, explanations=factors,
                                missing_features=missing, warnings=warnings, graph_context=context.get(path)))
    return redact_analysis_payload(dict(
        status="experimental", model_version=version, threshold=cut, limitations=limitations,
        operating_point=request.operating_point,
        commit_sha=result["repository"]["commit_sha"], graph_status=status, graph_limits_reached=reasons,
        analyzed_files=len(result["files"]), scored_files=len(scored),
        skipped_files=result["metrics"]["skipped_files"], unsupported=dict(unsupported),
        predictions_truncated=len(scored) > len(predictions), predictions=predictions,
        duration_ms=round((time.perf_counter() - start) * 1000, 3),
    ))
