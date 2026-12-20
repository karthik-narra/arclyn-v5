"""Read-only endpoints. Offline ML packages are never imported by the API."""
from fastapi import APIRouter, HTTPException

from ..quality.errors import QualityAnalysisTimeoutError
from ..repository import RepositoryError, RepositoryResourceError, RepositoryTimeoutError, RepositoryValidationError
from . import registry
from .prediction import LIMITATIONS, Unsupported, UnsupportedOperatingPoint, predict
from .schemas import MetricReport, ModelInfo, PredictionReport, PredictionRequest

router = APIRouter(tags=["Defect prediction"])


def current():
    try:
        return registry.load()
    except registry.Unavailable:
        raise HTTPException(503, detail={"code": "model_unavailable",
                                        "message": "No compatible locally verified model."}) from None


@router.get("/ml/model/info", response_model=ModelInfo)
def info():
    model = current()
    report = model["report"]
    return dict(model_version=report["model_version"], family=model["family"],
                status="experimental", trained_at=report["trained_at"],
                dataset_sha256=report["dataset"]["sha256"], schema_version=model["schema"],
                features=model["features"], threshold=model["threshold"], limitations=LIMITATIONS)


@router.get("/ml/model/metrics", response_model=MetricReport)
def metrics():
    report = current()["report"]
    return dict(model_version=report["model_version"], comparison=report["comparison"],
                global_importance=report["global_importance"], partitions=report["dataset"]["partitions"])


@router.post("/predict/defects", response_model=PredictionReport)
def defects(request: PredictionRequest):
    try:
        return predict(request, current())
    except UnsupportedOperatingPoint:
        raise HTTPException(422, detail={"code": "unsupported_operating_point"}) from None
    except Unsupported:
        raise HTTPException(422, detail={"code": "unsupported_repository",
                                        "message": "No eligible Python files."}) from None
    except RepositoryResourceError:
        raise HTTPException(413, detail={"code": "repository_resource_limit"}) from None
    except (RepositoryTimeoutError, QualityAnalysisTimeoutError):
        raise HTTPException(504, detail={"code": "repository_timeout"}) from None
    except RepositoryValidationError:
        raise HTTPException(422, detail={"code": "repository_validation_error"}) from None
    except RepositoryError:
        raise HTTPException(502, detail={"code": "repository_ingestion_error"}) from None
