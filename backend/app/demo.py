"""Read-only example service. No private routes, user inputs or persistence."""
from contextlib import asynccontextmanager
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response

from .assistant import brief, insights, services, store
from .assistant.chunks import Collector
from .assistant.vectors import Concepts
from .workspace import WorkspaceRequest, checked_analysis

ASSETS = {
    "demo.html": "text/html", "style.css": "text/css", "arclyn.css": "text/css",
    "logo.svg": "image/svg+xml", **{name + ".js": "text/javascript" for name in (
        "demo", "shared", "graph", "visual", "motion", "evidence", "client", "contracts", "report"
    )}
}
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob:; "
                               "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
    "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-cache",
}


def build_example(frontend, *, workspace=None):
    sample = json.loads((frontend / "example.json").read_bytes())
    collector = Collector()
    report = checked_analysis(WorkspaceRequest(files=sample["files"], polyglot=True,
                                               include_source=workspace is not None), collector)
    if workspace is not None:
        workspace.update(report, origin="bundled example")
    index = store.build(report, collector.finish(report), Concepts())
    index["configuration"] = {"experimental": False}
    result = services.sections(index, None, None, "complete", None, None)
    result["repository"] = "order-service"
    result["analysis"]["origin"] = "bundled example"
    result["brief"] = brief.project(result, "complete", index)
    result["brief"]["repository"] = "order-service"
    # Compute bounded upstream paths once, independent of user requests.
    result["impact"] = {n["id"]: insights.graph(index, n["id"])["affected_files"] for n in index["nodes"]}
    return result


def create_demo(frontend: Path):
    @asynccontextmanager
    async def lifespan(app):
        report = build_example(frontend)
        assets = {}
        for name, mime in ASSETS.items():
            p = frontend / name
            if p.is_file():
                assets[name] = (p.read_bytes(), mime)
        for name in ("demo.html", "demo.js", "style.css", "arclyn.css", "logo.svg"):
            if name not in assets:
                raise RuntimeError("Missing demo asset " + name)
        assets["report.json"] = (services.render("demo", report, "json"), "application/json")
        assets["report.pdf"] = (brief.pdf(report), "application/pdf")
        app.state.assets = assets
        yield

    demo = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @demo.get("/health")
    @demo.get("/ready")
    def ready():
        return {"status": "ok"}

    @demo.get("/ui/{name}")
    async def asset(name: str):
        item = demo.state.assets.get(name)
        if not item:
            raise HTTPException(404, "Demo asset unavailable.")
        data, mime = item
        return Response(data, media_type=mime, headers=HEADERS)

    @demo.get("/")
    async def home():
        return await asset("demo.html")

    return demo
