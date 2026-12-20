"""FastAPI application entry point."""

from typing import Any
import os
import sqlite3
from pathlib import Path
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .api.routes import router
from .ml.routes import router as ml_router
from .redaction import redact_sensitive_text
from .workspace import WorkspaceBodyLimit, router as workspace_router
from .assistant.routes import router as assistant_router
from .assistant.services import router as service_router

app = FastAPI(
    title="CodeGraph AI",
    description="Local repository analysis, optional mixed-language graphs, source retrieval and experimental Python risk.",
    version="0.5.0",
)
app.include_router(router)
app.include_router(ml_router)
app.include_router(workspace_router)
app.include_router(assistant_router)
app.include_router(service_router)
app.add_middleware(WorkspaceBodyLimit)

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / ("dist/ui" if os.getenv("ARCLYN_ASSETS") == "built" else "frontend")
if not (FRONTEND / "app.js").is_file():
    raise RuntimeError("Missing frontend assets. Run npm run build or use the source frontend.")
if FRONTEND.is_dir():
    app.mount("/ui", StaticFiles(directory=FRONTEND), name="ui")

    @app.get("/", include_in_schema=False)
    def workbench():
        return FileResponse(FRONTEND / "index.html", headers={
            "Cache-Control": "no-cache",
            "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
            "Referrer-Policy": "no-referrer",
        })


@app.exception_handler(RequestValidationError)
async def handle_request_validation_error(
    _request: Request,
    error: RequestValidationError,
) -> JSONResponse:
    """Return useful validation locations without echoing submitted values."""

    def safe_text(value: Any) -> str:
        text = redact_sensitive_text(str(value))
        return text.encode("utf-8", errors="replace").decode("utf-8")

    details = []
    for item in error.errors():
        location = [
            part if isinstance(part, int) else safe_text(part)
            for part in item.get("loc", ())
        ]
        if item.get("type") == "extra_forbidden" and location:
            location[-1] = "<extra_field>"
        details.append(
            {
                "type": safe_text(item.get("type", "validation_error")),
                "loc": location,
                "msg": safe_text(item.get("msg", "Request validation failed.")),
            }
        )
    return JSONResponse(status_code=422, content={"detail": details})


@app.exception_handler(sqlite3.Error)
async def storage_failure(_request, _error):
    return JSONResponse(status_code=503, content={"detail": "Local storage unavailable. Check space and permissions."})


@app.get("/ready", include_in_schema=False)
def ready():
    from .assistant.store import database
    with database() as db:
        db.execute("SELECT 1 FROM snapshots LIMIT 1").fetchone()
    if not (FRONTEND / "index.html").is_file():
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return {"status": "ok", "database": "available"}


mode = os.environ.get("ARCLYN_MODE", "local")
if os.environ.get("RENDER") == "true" and mode != "public":
    raise RuntimeError("Render requires ARCLYN_MODE=public")
if mode == "public":
    from .public import app
elif mode == "demo":
    from .demo import create_demo
    app = create_demo(FRONTEND)
elif mode != "local":
    raise RuntimeError("ARCLYN_MODE must be local, demo or public")
