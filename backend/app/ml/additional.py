"""Independent rows from two previously unused line-prediction members."""
import ast
from collections import Counter
from datetime import timezone
import io
import json
import sys
import time
import warnings
import zipfile

from ..analyzer.parser import analyze_parsed_source
from .acquire import DATA, ROOT, SIZE, digest, fetch, member
from .dataset import candidate, COLUMNS, load, partition
from .features import extract, fingerprint
from .study_features import enrich

BASE_HASH = "53c8f4b7fc63382fb35c50cbc3eabd9edc956a64cac35263ee6de71a294bbdfe"
PARTS = {
    "random/test": "b2c2d3ed912b13225a3ac951c949c5243c10cb50202efb32178513617ef90c5d",
    "time/val": "ff7b4c8b0e84b6cd45eb402fcd92c611cf32dc82255030823e5f189cd8dab354",
}


def baseline():
    data = (ROOT / "docs" / "ml-results.json").read_bytes()
    if digest(data) != BASE_HASH:
        raise ValueError("Historical benchmark changed")
    return json.loads(data)


def prepare(part):
    DATA.mkdir(parents=True, exist_ok=True)
    target = DATA / (part.replace("/", "-") + ".parquet")
    if not target.exists():
        with zipfile.ZipFile(io.BytesIO(fetch(SIZE-4096, 4096))) as z:
            raw = member(z.getinfo("line_bug_prediction_splits/" + part + ".parquet.gzip"))
            if digest(raw) != PARTS[part]:
                raise ValueError("Member checksum mismatch")
            target.write_bytes(raw)
    if target.is_symlink() or target.stat().st_size > 50_000_000 or digest(target.read_bytes()) != PARTS[part]:
        raise ValueError("Invalid member")
    return target


def reserve(old):
    return ({r["ast"] for r in old}, {(r["repo"], r["path"]) for r in old},
            {r["commit"] for r in old})


def build(test=False):
    import pyarrow.parquet as pq
    started = time.monotonic()
    original, manifest = load()
    if manifest != baseline()["dataset"]:
        raise ValueError("Baseline manifest mismatch")
    codes, paths, commits = reserve(original)
    output = []
    if not test:
        for row in original:
            if row["split"] != "test":
                output.append(dict(row, features=enrich(row["features"], row["path"])))
    else:
        prior = read_rows("development")
        codes.update(r["ast"] for r in prior)
        commits.update(r["commit"] for r in prior)
    excluded = Counter()
    eligible = {}
    for part in PARTS if test else ("random/test",):
        f = pq.ParquetFile(prepare(part))
        if f.metadata.num_rows != 10000:
            raise ValueError("Row count changed")
        for batch in f.iter_batches(batch_size=64, columns=COLUMNS, use_threads=False):
            for row in batch.to_pylist():
                split = partition(row["repo"], row["datetime"].astimezone(timezone.utc).year)
                if not split or (split == "test") != test:
                    excluded["outside_cohort"] += 1
                    continue
                # The v1 validator requires its original member roles.
                try:
                    item = candidate(row, "time/test" if test else "random/val")
                except ValueError as e:
                    excluded[str(e)] += 1
                    continue
                key = (item["repo"], item["path"])
                if key in paths or item["commit"] in commits:
                    excluded["prior_path_or_commit"] += 1
                    continue
                if key in eligible:
                    excluded["repeated_path"] += 1
                    if eligible[key]["at"] <= item["at"]:
                        continue
                eligible[key] = item
    for r in sorted(eligible.values(), key=lambda r: (r["split"], r["at"], r["path"])):
        if time.monotonic()-started > 900:
            raise TimeoutError()
        source = r.pop("source")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(source, type_comments=True)
            code = fingerprint(tree)
            if code in codes:
                excluded["duplicate_ast"] += 1
                continue
            record = analyze_parsed_source(source, "file.py", tree)
            data = extract(source, tree, record, "file.py")
        except (SyntaxError, ValueError, RecursionError, OverflowError):
            excluded["parse"] += 1
            continue
        if "features" not in data:
            excluded["quality"] += 1
            continue
        codes.add(code)
        output.append(dict(r, ast=code, features=enrich(data["features"], r["path"])))
    key = "holdout" if test else "development"
    raw = "".join(json.dumps(r, sort_keys=True) + "\n" for r in output).encode()
    (DATA / (key + ".jsonl")).write_bytes(raw)
    stats = dict(exclusions=excluded, sha256=digest(raw), total=len(output))
    (DATA / (key + ".json")).write_text(json.dumps(stats, indent=2))
    print(key, stats, round(time.monotonic()-started, 1))


def read_rows(key):
    path = DATA / (key + ".jsonl")
    if path.stat().st_size > 32_000_000:
        raise ValueError("Study size limit")
    data = path.read_bytes()
    if key in {"development", "holdout"} and digest(data) != json.loads(
        (DATA / (key + ".json")).read_bytes()
    )["sha256"]:
        raise ValueError("Study data changed")
    return [json.loads(line) for line in data.splitlines()]


if __name__ == "__main__":
    if sys.argv[1:] == ["acquire"]:
        for part in PARTS:
            prepare(part)
    elif sys.argv[1:] in (["development"], ["holdout"]):
        build(sys.argv[1] == "holdout")
    else:
        raise SystemExit("Choose acquire, development or holdout")
