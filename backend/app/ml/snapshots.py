"""Separate offline prospective corrective-edit proxy. No imported project code."""
import ast
from collections import Counter
from datetime import datetime, timezone
import json
import re
import sys
import time
import warnings

from ..analyzer.parser import analyze_parsed_source
from ..graph.builder import build_knowledge_graph, GraphBuildLimits
from ..repository import discover_files
from .acquire import DATA, ROOT, digest
from .cohorts import CACHE, COHORTS, run
from .features import extract, fingerprint, graph_context, MAX_BYTES
from .study_features import HISTORY, enrich

FIX = re.compile(r"\b(?:fix(?:es|ed|ing)?|bug(?:fix)?|regression|hotfix)\b", re.I)


def changes(text, lower, upper):
    """Git numstat with no renames. Keep only events inside the indicated UTC window."""
    events = {}
    active = False
    for line in text.split("\n"):
        if line.startswith("@@"):
            stamp, subject = line[2:].split(" ", 1)
            stamp = int(stamp)
            active = lower <= stamp < upper
            corrective = bool(FIX.search(subject))
        elif active and line.count("\t") == 2:
            added, removed, path = line.split("\t")
            if not added.isdigit() or not removed.isdigit():
                continue
            event = events.setdefault(path, [0, 0, 0, 0, 184])
            event[0] += int(added)
            event[1] += int(removed)
            event[2] += 1
            event[3] += int(corrective and int(removed) > 0)
            event[4] = min(event[4], (upper - stamp) // 86400)
    return events


def stats(folder, first, last, lower, upper):
    text = run(folder, "log", "--first-parent", "--diff-merges=first-parent", "--no-renames",
               "--no-ext-diff", "--no-textconv", "--format=@@%ct %s", "--numstat",
               first + ".." + last, "--", "*.py")
    if len(text) > 24_000_000:
        raise ValueError("history size")
    return changes(text, lower, upper)


def snapshot(folder, slug, year, split, *, study_pins=None):
    pins = json.loads((folder / ".git" / "study.json").read_text())
    expected = study_pins if study_pins is not None else json.loads((ROOT / "datasets" / "snapshot-pins.json").read_bytes())
    if pins != expected[split][slug]:
        raise ValueError("Repository history differs from frozen revisions")
    if not all(re.fullmatch("[0-9a-f]{40}", pins[k]) for k in ("start", "snapshot", "end")):
        raise ValueError("pins")
    first, middle, end = [int(datetime(y, m, 1, tzinfo=timezone.utc).timestamp())
                          for y, m in [(year, 1), (year, 7), (year+1, 1)]]
    sha = pins["snapshot"]
    run(folder, "checkout", "--detach", sha)
    if run(folder, "rev-parse", "HEAD").strip() != sha:
        raise ValueError("wrong checkout")
    files = discover_files(folder, max_files=5000, max_total_size=120_000_000,
                           deadline=time.monotonic() + 90)
    previous = stats(folder, pins["start"], sha, first, middle)
    records, rows, skipped = [], [], Counter()
    for item in files.files:
        if item.kind == "config":
            continue
        if item.size > MAX_BYTES:
            skipped["size"] += 1
            continue
        try:
            source = item.absolute_path.read_text(encoding="utf-8-sig")
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(source, type_comments=True)
            analysis = analyze_parsed_source(source, item.path, tree)
            analysis.update(path=item.path, status="success", kind=item.kind)
            metrics = extract(source, tree, analysis, item.path)
            if "features" not in metrics:
                skipped[metrics["reason"]] += 1
                continue
            key = fingerprint(tree)
        except (SyntaxError, UnicodeError, ValueError, RecursionError, OverflowError):
            skipped["unparseable"] += 1
            continue
        records.append(analysis)
        values = enrich(metrics["features"], item.path)
        values.update(zip(HISTORY, previous.get(item.path, [0, 0, 0, 0, 184])))
        rows.append(dict(repo=slug, path=item.path, split=split, ast=key, commit=sha,
                         at=f"{year}-07-01", features=values))
    graph, meta = build_knowledge_graph(
        dict(owner=slug.split("/")[0], name=slug.split("/")[1], commit_sha=sha), records,
        GraphBuildLimits(max_nodes=50000, max_edges=100000, max_diagnostics=0, timeout_seconds=60))
    context = graph_context(graph, bool(meta["truncation_reasons"]))
    for r in rows:
        r["features"].update(context.get(r["path"], {}))
    # Label branch is isolated from the pre-July features.
    after = stats(folder, sha, pins["end"], middle, end)
    for r in rows:
        r["label"] = int(after.get(r["path"], [0]*4)[3] > 0)
    return rows, dict(pins=pins, skipped=dict(skipped), graph_limits=meta["truncation_reasons"],
                      snapshot_files=len(records))


def build(split):
    year, slugs = COHORTS[split]
    DATA.mkdir(parents=True, exist_ok=True)
    out = DATA / ("snapshots-" + split + ".jsonl")
    metadata = {}
    start = time.monotonic()
    with out.open("wb") as handle:
        for slug in slugs:
            folder = CACHE / slug.replace("/", "--")
            if not folder.exists():
                raise ValueError("Missing repository " + slug)
            if time.monotonic() - start > 1100:
                raise TimeoutError
            rows, metadata[slug] = snapshot(folder, slug, year, split)
            for r in rows:
                handle.write((json.dumps(r, sort_keys=True) + "\n").encode())
            print(slug, len(rows), round(time.monotonic()-start, 1), flush=True)
    (DATA / (split + "-pins.json")).write_text(json.dumps(metadata, indent=2))
    print(split, digest(out.read_bytes()))


if __name__ == "__main__":
    for split in sys.argv[1:]:
        build(split)
