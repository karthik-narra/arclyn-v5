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
from starlette.middleware.gzip import GZipMiddleware

from .demo import ASSETS, HEADERS, build_example
from .public_cloud import Sessions, ask
from .public_worker import package
from .repository import normalize_github_url, RepositoryValidationError

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
ERRORS = {
    413: "Project exceeds public limits. Try a smaller repository.",
    422: "Use a public GitHub project with supported UTF-8 source on its default branch.",
    429: "Analysis capacity reached. Retry in a minute.",
    502: "GitHub archive unavailable. Check the repository's visibility and URL.",
    504: "Analysis timed out. Try a smaller project.",
    503: "Analysis unavailable. Retry later.",
}


@asynccontextmanager
async def lifespan(app):
    app.state.example = package(build_example(FRONTEND))
    app.state.recent = deque()
    app.state.busy = False
    app.state.cloud = Sessions()
    try:
        yield
    finally:
        app.state.cloud.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=3)
app.add_api_route("/api/assist", ask, methods=["POST"])


@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.update(HEADERS)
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
    return {"status": "ok"}


@app.get("/robots.txt")
async def robots():
    return Response("User-agent: *\nAllow: /\nDisallow: /api/\n", media_type="text/plain")


@app.get("/")
async def home():
    return Response((FRONTEND / "public.html").read_bytes(), media_type="text/html")


@app.get("/ui/{name}")
async def asset(name: str):
    mime = {**ASSETS, "public.js": "text/javascript"}.get(name)
    if not mime or name.startswith("demo."):
        raise HTTPException(404)
    return Response((FRONTEND / name).read_bytes(), media_type=mime)


@app.get("/api/example")
async def example(request: Request):
    return app.state.cloud.attach(request, Response(app.state.example, media_type="application/json"))


async def run_worker(url):
    # Only the parent owns the temp directory. Reap it even after a worker kill.
    with tempfile.TemporaryDirectory(prefix="arclyn-") as tmp:
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH") if k in os.environ}
        env.update(TMPDIR=tmp, TEMP=tmp, TMP=tmp, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "backend.app.public_worker", cwd=ROOT, env=env,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            output, _ = await asyncio.wait_for(process.communicate(url.encode()), timeout=30)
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
        if not isinstance(value, dict) or list(value) != ["url"]:
            raise ValueError
        return normalize_github_url(value["url"])[0]
    except (ValueError, UnicodeError, RepositoryValidationError):
        raise HTTPException(422, ERRORS[422]) from None


@app.post("/api/analyze")
async def analyze(request: Request):
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise HTTPException(415, "Expected JSON.")
    if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        raise HTTPException(403, "Cross-site requests are disabled.")
    try:
        url = await asyncio.wait_for(read_url(request), 5)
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
        return app.state.cloud.attach(request, await run_worker(url))
    finally:
        app.state.busy = False
