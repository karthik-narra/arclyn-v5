"""Loopback browser fixture. No external requests, no real credentials."""
import io
import os
from pathlib import Path
import secrets
import sys
import tarfile

import uvicorn
from fastapi import Response

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import public, public_cloud, public_worker


async def fixture_provider(model, body):
    if model == public_cloud.EMBED:
        return {"data": [[1] + [0] * 383 for _ in body["text"]]}
    return {"response": "Browser test fixture [1]."}


def archive(url, revision="HEAD"):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as out:
        src = f"def total(): return {1 if revision == 'v1' else 2}\n".encode()
        entry = tarfile.TarInfo("shop/main.py")
        entry.size = len(src)
        out.addfile(entry, io.BytesIO(src))
    return stream.getvalue()


async def worker(url, *, revision=None, workspace=False):
    data = {} if workspace else None
    report = public_worker.analyze(url, revision=revision, workspace=data)
    return Response(public_worker.package(report, data), media_type="application/json")


if __name__ == "__main__":
    os.environ.update(ARCLYN_PUBLIC_AI="cloudflare-free", CLOUDFLARE_ACCOUNT_ID=secrets.token_hex(16),
                      CLOUDFLARE_API_TOKEN=secrets.token_urlsafe(32))
    public.run_worker = worker
    public_worker.download = archive
    public_cloud.provider = fixture_provider
    uvicorn.run(public.app, host="127.0.0.1", port=int(sys.argv[1]), access_log=False, log_level="warning")
