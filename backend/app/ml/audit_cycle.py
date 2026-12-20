"""Read-only checks on the observed reference and expanded SZZ evidence."""
from collections import Counter
import json
import numpy as np
import pyarrow.parquet as pq

from . import acquire, additional, registry
from .dataset import COLUMNS, load
from .holdout import audit
from .study import encode, score_rows


def alignment(rows):
    expected = {(r["repo"], r["path"], r["commit"]): r["label"] for r in rows}
    matched = set()
    counts = Counter(conflicting_labels=0)
    for part in (*acquire.PARTS, *additional.PARTS):
        path = acquire.verified(part) if part in acquire.PARTS else additional.prepare(part)
        for batch in pq.ParquetFile(path).iter_batches(batch_size=64, columns=COLUMNS, use_threads=False):
            for row in batch.to_pylist():
                key = row["repo"], (row["filepath"] or "").replace(chr(92), "/"), row["commit"]
                if key not in expected:
                    continue
                if int(bool(row["lines"])) != expected[key]:
                    counts["conflicting_labels"] += 1
                    continue
                if key in matched:
                    counts["repeat_matches"] += 1
                    continue
                matched.add(key)
                if not expected[key]:
                    continue
                lines = row["content"].decode("utf-8-sig").splitlines()
                flagged = [lines[n - 1].strip() for n in row["lines"]]
                code = [s for s in flagged if s and not s.startswith("#")]
                counts["positive_files"] += 1
                counts["only_blank_or_comment"] += int(not code)
                counts["labelled_lines"] += len(flagged)
                counts["blank_or_comment"] += len(flagged) - len(code)
    if len(matched) != len(rows):
        raise ValueError("Source identity mismatch")
    return dict(counts, matched=len(matched))


def run():
    old = additional.baseline()
    model = registry.load()
    rows = load()[0]
    report = {}
    for split in ("validation", "test"):
        subset = [r for r in rows if r["split"] == split]
        y = np.array([r["label"] for r in subset])
        scores = score_rows(model, subset)
        original = audit(y, scores, model["threshold"])
        for key, value in old["comparison"]["xgboost"][split].items():
            np.testing.assert_allclose(original[key], value, atol=1e-10, rtol=0)
        report[split] = dict(original=original, median_score=float(np.median(scores)))
        if split == "validation":
            report[split]["half"] = audit(y, scores, 0.5)
        else:
            train = [r for r in rows if r["split"] == "train"]
            prior = sum(r["label"] for r in train) / len(train)
            report[split]["majority"] = audit(y, np.zeros(len(y)), 0.5)
            report[split]["prior"] = audit(y, np.full(len(y), prior), 0.5)
    report["alignment"] = alignment([r for r in rows if r["split"] == "test"] +
                                    additional.read_rows("development") + additional.read_rows("holdout"))
    print(encode(report).decode())


if __name__ == "__main__":
    run()
