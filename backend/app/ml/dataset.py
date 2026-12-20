"""Offline build of a disjoint project and forward-time benchmark."""
import ast
import json
import re
import time
import warnings
from collections import Counter
from datetime import timezone
from pathlib import PurePosixPath

from ..analyzer.parser import analyze_parsed_source
from .acquire import DATA, PARTS, ROOT, digest, verified
from .features import MAX_BYTES, NAMES, VERSION, extract, fingerprint, validate

ROWS = DATA / "features.jsonl"
MANIFEST = ROOT / "datasets" / "manifest.json"
SEED = 173
VALIDATION = {"core", "ray", "localstack", "black", "jax"}
TEST = {"lightning", "airflow", "transformers", "openpilot", "poetry"}
SPLITS = ("train", "validation", "test")
COLUMNS = ["repo", "commit", "datetime", "filepath", "content", "lines"]


def partition(repo, year):
    if repo in TEST:
        return "test" if year == 2022 else None
    if repo in VALIDATION:
        return "validation" if 2020 <= year <= 2021 else None
    return "train" if year <= 2019 else None


def candidate(row, part):
    if any(row[k] is None for k in COLUMNS):
        raise ValueError("missing")
    repo = row["repo"]
    path = row["filepath"].replace("\\", "/")
    stamp = row["datetime"].astimezone(timezone.utc)
    split = partition(repo, stamp.year)
    if not split or (split == "test") != (part == "time/test"):
        raise ValueError("outside_design")
    raw = row["content"]
    if not (re.fullmatch(r"[\w.-]+", repo) and re.fullmatch("[0-9a-f]{40}", row["commit"])
            and path.endswith(".py") and not path.startswith("/") and ":" not in path
            and ".." not in PurePosixPath(path).parts and "\0" not in path):
        raise ValueError("invalid_identity")
    if not raw or len(raw) > MAX_BYTES or b"\0" in raw:
        raise ValueError("size_or_binary")
    try:
        source = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeError:
        raise ValueError("encoding") from None
    lines = row["lines"]
    limit = len(source.splitlines())
    if not isinstance(lines, list) or any(type(n) is not int or not 1 <= n <= limit for n in lines):
        raise ValueError("invalid_label")
    return dict(repo=repo, path=path, commit=row["commit"], at=stamp.isoformat(),
                label=int(bool(lines)), split=split, source=source)


def check(rows):
    if not 1 <= len(rows) <= 6000:
        raise ValueError("Invalid row count")
    codes, paths, projects, commits = set(), set(), {}, {}
    times = {s: [] for s in SPLITS}
    for row in rows:
        split = row["split"]
        if (split not in SPLITS or type(row["label"]) is not int or row["label"] not in (0, 1)
                or split != partition(row["repo"], int(row["at"][:4]))):
            raise ValueError("Invalid partition or label")
        validate(row["features"])
        if projects.setdefault(row["repo"], split) != split or commits.setdefault(row["commit"], split) != split:
            raise ValueError("Group leakage")
        key = (row["repo"], row["path"])
        if row["ast"] in codes or key in paths:
            raise ValueError("Duplicate snapshot")
        codes.add(row["ast"])
        paths.add(key)
        times[split].append(row["at"])
    for split in SPLITS:
        if {r["label"] for r in rows if r["split"] == split} != {0, 1}:
            raise ValueError("Both classes required in every split")
    if any(max(times[a]) >= min(times[b]) for a, b in zip(SPLITS, SPLITS[1:])):
        raise ValueError("Time leakage")


def describe(rows):
    result = {}
    for name in SPLITS:
        group = [r for r in rows if r["split"] == name]
        result[name] = dict(rows=len(group), positives=sum(r["label"] for r in group),
                            projects=dict(sorted(Counter(r["repo"] for r in group).items())),
                            first=min(r["at"] for r in group), last=max(r["at"] for r in group),
                            missing={k: sum(r["features"][k] is None for r in group) for k in NAMES})
    return result


def build():
    import pyarrow.parquet as pq
    started = time.monotonic()
    counts, missing, groups = Counter(), Counter(), {}
    for part in PARTS:
        file = pq.ParquetFile(verified(part))
        if file.metadata.num_rows != 10000 or not set(COLUMNS) <= set(file.schema_arrow.names):
            raise ValueError("Unexpected Parquet schema")
        for batch in file.iter_batches(batch_size=64, columns=COLUMNS, use_threads=False):
            for raw in batch.to_pylist():
                missing.update(k for k in COLUMNS if raw[k] is None)
                try:
                    item = candidate(raw, part)
                except ValueError as err:
                    counts[str(err)] += 1
                    continue
                key = (item["repo"], item["path"])
                if key in groups:
                    counts["repeat_path"] += 1
                    if groups[key]["at"] <= item["at"]:
                        continue
                groups[key] = item
    ordered = sorted(groups.values(), key=lambda r: (
        SPLITS.index(r["split"]), digest(f"{SEED}/{r['repo']}/{r['path']}".encode())))
    print("Eligible paths", len(ordered), counts, flush=True)
    rows, seen, sampled = [], set(), Counter()
    for row in ordered:
        if time.monotonic() - started > 900:
            raise TimeoutError("Feature extraction exceeded 900 seconds")
        if sampled[row["repo"]] >= 300:
            counts["project_cap"] += 1
            continue
        source = row.pop("source")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(source, type_comments=True)
            code = fingerprint(tree)
            if code in seen:
                counts["duplicate_ast"] += 1
                continue
            metrics = extract(source, tree, analyze_parsed_source(source, "file.py", tree), "file.py")
        except (SyntaxError, RecursionError, ValueError, OverflowError):
            counts["parse_failed"] += 1
            continue
        if "features" not in metrics:
            counts[metrics["reason"]] += 1
            continue
        sampled[row["repo"]] += 1
        seen.add(code)
        rows.append(dict(row, ast=code, **metrics))
        if len(rows) % 500 == 0:
            print(len(rows), round(time.monotonic()-started, 2), flush=True)
    check(rows)
    payload = "".join(json.dumps(r, sort_keys=True, allow_nan=False) + "\n" for r in rows).encode()
    manifest = dict(dataset="Defectors v2", doi="10.5281/zenodo.7708984", license="CC-BY-4.0",
                    members=PARTS, input_rows=20000, raw_nulls={c: missing[c] for c in COLUMNS},
                    seed=SEED, schema=VERSION, features=NAMES, excluded=dict(counts),
                    partitions=describe(rows), sha256=digest(payload))
    formatted = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    if MANIFEST.exists() and json.loads(formatted) != json.loads(MANIFEST.read_bytes()):
        raise ValueError("Reproduction differs from frozen dataset")
    ROWS.write_bytes(payload)
    if not MANIFEST.exists():
        MANIFEST.write_text(formatted, encoding="utf-8")
    print(manifest, round(time.monotonic()-started, 2))


def load():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if ROWS.stat().st_size > 12_000_000:
        raise ValueError("Dataset too large")
    data = ROWS.read_bytes()
    if (digest(data) != manifest["sha256"] or manifest["features"] != list(NAMES)
            or manifest["schema"] != VERSION or manifest["members"] != PARTS):
        raise ValueError("Incompatible manifest")
    rows = [json.loads(line) for line in data.splitlines()]
    check(rows)
    if describe(rows) != manifest["partitions"]:
        raise ValueError("Invalid dataset profile")
    return rows, manifest


if __name__ == "__main__":
    build()
