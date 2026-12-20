"""Only fit on a training fold. Counts are log-compressed to reduce skew."""
import numpy as np
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler

from .features import validate


def arrays(rows):
    return (np.array([validate(r["features"]) for r in rows], dtype=float),
            np.array([r["label"] for r in rows]), np.array([r["repo"] for r in rows]))


def pipeline(estimator):
    return Pipeline([
        ("median", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("log", FunctionTransformer(np.log1p)),
        ("scale", StandardScaler()),
        ("model", estimator),
    ])
