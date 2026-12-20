"""Local data-only model format. Never unpickle estimators or accept API paths."""
import hashlib
import hmac
import json
import math
import os
import struct
from pathlib import Path

from .features import NAMES, VERSION

ROOT = Path(__file__).resolve().parents[3]
ARTIFACT = ROOT / "models" / "defectors-v1.json"
KEY = ROOT / ".model-key"


class Unavailable(Exception):
    pass


def validate_bundle(bundle):
    names = bundle["features"]
    if (bundle["schema"] != VERSION or names != list(NAMES)
            or not 0 <= bundle["threshold"] <= 1 or not bundle["validated"]
            or bundle["family"] not in {"logistic", "forest", "gradient", "xgboost"}):
        raise ValueError("Invalid model")
    for field in ("median", "mean", "scale", "low", "high"):
        values = bundle[field]
        if len(values) != len(names) or not all(math.isfinite(v) for v in values):
            raise ValueError("Invalid preprocessing")
    if min(bundle["scale"]) <= 0:
        raise ValueError("Invalid scale")
    if bundle["family"] == "logistic" and (
        len(bundle["weights"]) != len(names) or not all(math.isfinite(w) for w in bundle["weights"])
    ):
        raise ValueError("Invalid logistic weights")
    if not math.isfinite(score(bundle, bundle["median"])):
        raise ValueError("Invalid model score")


def save(bundle):
    artifact = ARTIFACT
    validate_bundle(bundle)
    data = json.dumps(bundle, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
    if len(data) > 8_000_000:
        raise ValueError("Artifact too large")
    artifact.parent.mkdir(exist_ok=True)
    if not KEY.exists():
        with KEY.open("xb") as out:
            out.write(os.urandom(32))
        KEY.chmod(0o600)
    if KEY.is_symlink() or KEY.stat().st_size != 32:
        raise ValueError("Invalid local key")
    signature = hmac.new(KEY.read_bytes(), data, hashlib.sha256).hexdigest()
    tmp = artifact.with_suffix(".tmp")
    with tmp.open("xb") as handle:
        handle.write(signature.encode() + b"\n" + data)
    tmp.replace(artifact)


def load():
    artifact = ARTIFACT
    try:
        if (artifact.is_symlink() or KEY.is_symlink() or KEY.stat().st_size != 32
                or artifact.stat().st_size > 8_000_065):
            raise ValueError
        signature, data = artifact.read_bytes().split(b"\n", 1)
        expected = hmac.new(KEY.read_bytes(), data, hashlib.sha256).hexdigest().encode()
        if not hmac.compare_digest(signature, expected):
            raise ValueError
        bundle = json.loads(data)
        validate_bundle(bundle)
        return bundle
    except (OSError, ValueError, TypeError, ArithmeticError, LookupError, RecursionError) as exc:
        raise Unavailable("No trusted compatible model") from exc


def score(model, values):
    if len(values) != len(model["features"]):
        raise ValueError("Wrong feature count")
    value = raw_score(model, values)
    if model.get("calibration"):
        slope, offset = model["calibration"]
        return 1 / (1 + math.exp(-max(-50, min(50, slope * value + offset))))
    return value


def raw_score(model, values):
    x = [(math.log1p(v if v is not None else median) - mean) / scale
         for v, median, mean, scale in zip(values, model["median"], model["mean"], model["scale"])]
    raw = model["bias"]
    family = model["family"]
    if family == "logistic":
        raw += sum(a * b for a, b in zip(x, model["weights"]))
    else:
        # sklearn and XGBoost traverse trees using float32 inputs.
        fmt = f"{len(values)}f"
        x = struct.unpack(fmt, struct.pack(fmt, *x))
        for tree in model["trees"]:
            index = 0
            for _ in range(32):
                node = tree[index]
                if len(node) == 1:
                    raw += node[0]
                    break
                feature, cut, left, right = node
                lower = x[feature] < cut if family == "xgboost" else x[feature] <= cut
                index = left if lower else right
            else:
                raise ValueError("Invalid tree depth")
        if family in {"forest", "extra"}:
            return raw / len(model["trees"])
    return 1 / (1 + math.exp(-max(-700, min(700, raw))))
