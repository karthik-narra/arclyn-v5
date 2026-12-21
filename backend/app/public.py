"""Public ASGI entry point. No local router, credentials, uploads or saved sessions."""
import asyncio
from collections import deque
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import sys
import tempfile
import time

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from starlette.middleware.gzip import GZipMiddleware

from .demo import HEADERS, build_example
from .public_cloud import Sessions, ask, enabled
from .public_review import Reviews, router, tab
from .public_worker import package, validate_revision
from .repository import normalize_github_url, RepositoryValidationError

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / "artifacts/runs/browser-runtime"
GGUF_FILES = {"index.min.js": "text/javascript", "wllama.wasm": "application/wasm", "LICENCE": "text/plain"}
RUNTIME_FILES = {"transformers.min.js": "text/javascript", "LICENSE": "text/plain",
                 "ort-wasm-simd-threaded.jsep.mjs": "text/javascript",
                 "ort-wasm-simd-threaded.jsep.wasm": "application/wasm"}
FRONTEND = ROOT / ("dist/ui" if os.getenv("ARCLYN_ASSETS") == "built" else "frontend")
ASSETS = {
    "logo.svg": "image/svg+xml", "example.json": "application/json",
    **{name + ".css": "text/css" for name in ("style", "assistant", "arclyn")},
    **{name + ".js": "text/javascript" for name in (
        "app", "assistant", "browser-qa", "browser-worker", "charts", "client", "cloud", "contracts", "controls", "evidence",
        "graph", "health", "home", "intelligence", "messages", "motion", "paths", "report", "qwen", "qwen-worker",
        "shared", "shell", "theme", "tools", "views", "visual",
    )},
}
ERRORS = {
    413: "Project exceeds public limits. Try a smaller repository.",
    422: "Use a public GitHub project with supported UTF-8 source and a valid branch, tag or commit.",
    429: "Analysis capacity reached. Retry in a minute.",
    502: "GitHub archive unavailable. Check the repository's visibility and URL.",
    504: "Analysis timed out. Try a smaller project.",
    503: "Analysis unavailable. Retry later.",
}


@asynccontextmanager
async def lifespan(app):
    workspace = {}
    report = build_example(FRONTEND, workspace=workspace)
    app.state.example = package(report)
    app.state.workspace = package(report, workspace)
    app.state.home = (FRONTEND / "index.html").read_bytes().replace(
        b'<html lang="en"', b'<html lang="en" data-mode="public"', 1)
    if b'data-mode="public"' not in app.state.home:
        raise RuntimeError("Public mode marker missing")
    app.state.browser_ai = os.getenv("ARCLYN_BROWSER_AI") == "distilbert"
    if app.state.browser_ai:
        if not all((RUNTIME / name).is_file() for name in RUNTIME_FILES | GGUF_FILES):
            raise RuntimeError("Run scripts/browser_runtime.py before enabling browser inference")
        app.state.home = app.state.home.replace(b'data-mode="public"', b'data-mode="public" data-ai="browser"', 1)
    app.state.recent = deque()
    app.state.busy = False
    app.state.cloud = Sessions()
    app.state.reviews = Reviews()
    try:
        yield
    finally:
        app.state.cloud.close()
        app.state.reviews.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=3)
app.add_api_route("/api/assist", ask, methods=["POST"])
app.include_router(router)


@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.update(HEADERS)
    if request.url.path in ("/ui/browser-worker.js", "/ui/qwen-worker.js") and app.state.browser_ai:
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; "
            "connect-src 'self' https://huggingface.co https://*.hf.co https://*.xethub.hf.co; "
            "frame-ancestors 'none'; base-uri 'none'")
        if request.url.path == "/ui/qwen-worker.js":
            response.headers["Content-Security-Policy"] += "; worker-src blob:"
    if request.url.path.startswith(("/runtime/3.8.1/", "/runtime/wllama-4.1.0/")) and response.status_code == 200:
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    if request.url.path != "/":
        response.headers["X-Robots-Tag"] = "noindex"
    return response


@app.get("/health")
@app.get("/ready")
async def ready():
    return {"status": "ok", "cloud_configured": enabled(), "analysis_busy": app.state.busy}


@app.get("/robots.txt")
async def robots():
    return Response("User-agent: *\nAllow: /\nDisallow: /api/\n", media_type="text/plain")


@app.get("/")
async def home():
    return Response(app.state.home, media_type="text/html")


@app.get("/ui/{name}")
async def asset(name: str):
    mime = ASSETS.get(name)
    if not mime or not (FRONTEND / name).is_file():
        raise HTTPException(404)
    return Response((FRONTEND / name).read_bytes(), media_type=mime)


@app.get("/runtime/3.8.1/{name}")
async def runtime_asset(name: str):
    if not app.state.browser_ai or name not in RUNTIME_FILES:
        raise HTTPException(404)
    return FileResponse(RUNTIME / name, media_type=RUNTIME_FILES[name])


@app.get("/runtime/wllama-4.1.0/{name}")
async def gguf_runtime(name: str):
    if not app.state.browser_ai or name not in GGUF_FILES:
        raise HTTPException(404)
    return FileResponse(RUNTIME / name, media_type=GGUF_FILES[name])


@app.get("/api/example")
async def example(request: Request):
    owner = tab(request)
    data = app.state.workspace if owner else app.state.example
    return attach(request, owner, Response(data, media_type="application/json"))


def attach(request, owner, response):
    response = app.state.cloud.attach(request, response)
    return app.state.reviews.attach(owner, response) if owner else response


async def run_worker(url, *, revision=None, workspace=False):
    # Only the parent owns the temp directory. Reap it even after a worker kill.
    with tempfile.TemporaryDirectory(prefix="arclyn-") as tmp:
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH") if k in os.environ}
        env.update(TMPDIR=tmp, TEMP=tmp, TMP=tmp, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "backend.app.public_worker", cwd=ROOT, env=env,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            job = json.dumps(dict(url=url, revision=revision, workspace=workspace)).encode()
            output, _ = await asyncio.wait_for(process.communicate(job), timeout=30)
        except TimeoutError:
            raise HTTPException(504, ERRORS[504]) from None
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        if process.returncode:
            code = {13: 413, 14: 504, 12: 502, 22: 422, -24: 504}.get(process.returncode, 503)
            raise HTTPException(code, ERRORS[code])
        return Response(output, media_type="application/json")


async def read_url(request):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 512:
            raise HTTPException(413, "Request too large.")
        data.extend(chunk)
    try:
        value = json.loads(data)
        if not isinstance(value, dict) or set(value) not in ({"url"}, {"url", "ref"}):
            raise ValueError
        revision = validate_revision(value["ref"]) if "ref" in value else None
        return normalize_github_url(value["url"])[0], revision
    except (ValueError, UnicodeError, RepositoryValidationError):
        raise HTTPException(422, ERRORS[422]) from None


@app.post("/api/analyze")
async def analyze(request: Request):
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise HTTPException(415, "Expected JSON.")
    if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        raise HTTPException(403, "Cross-site requests are disabled.")
    try:
        owner = tab(request)
        url, revision = await asyncio.wait_for(read_url(request), 5)
    except TimeoutError:
        raise HTTPException(408, "Request timed out.") from None

    # Single event loop / one worker. The hard global cap holds even if a
    # forwarded client identifier is missing or spoofed.
    client = request.client.host if request.client else "unknown"
    if os.getenv("RENDER") == "true":
        client = request.headers.get("cf-connecting-ip", client)[:64]
    now = time.monotonic()
    recent = app.state.recent
    while recent and now - recent[0][0] >= 60:
        recent.popleft()
    if app.state.busy or len(recent) >= 12 or sum(key == hash(client) for _, key in recent) >= 4:
        raise HTTPException(429, ERRORS[429], headers={"Retry-After": "60"})
    recent.append((now, hash(client)))
    app.state.busy = True
    try:
        if owner or revision:
            response = await run_worker(url, revision=revision, workspace=bool(owner))
        else:
            response = await run_worker(url)
        return attach(request, owner, response)
    finally:
        app.state.busy = False
