"""Bounded public projections. No local index lookups, model controls or uploaded reports."""
import asyncio
from collections import OrderedDict, deque
import json
import re
import secrets
import time

from fastapi import APIRouter, HTTPException, Query, Request, Response

from .assistant import brief, insights, services
from .public_worker import MAX_OUTPUT

router = APIRouter(prefix="/api/review")
EXPIRED = "Public revision expired or unavailable. Analyze it again."
TTL = 600
MEDIA = {"json": "application/json", "pdf": "application/pdf", "csv": "text/csv",
         "md": "text/markdown", "zip": "application/zip"}


def tab(request):
    value = request.headers.get("X-Arclyn-Tab", "")
    if value and (not re.fullmatch("[a-f0-9]{64}", value)
                  or request.headers.get("sec-fetch-site") != "same-origin"):
        raise HTTPException(403, "Use the same Arclyn tab.")
    return value


class Reviews:
    """Keep only already redacted report bytes. Never store Code Explorer sources."""
    def __init__(self):
        self.entries = OrderedDict()
        self.recent = deque()
        self.busy = False

    def attach(self, owner, response):
        bundle = json.loads(response.body)
        report = bundle["report"]
        encoded = services.render("public", report, "json")
        if len(encoded) > 1_200_000:
            raise HTTPException(413, "Report too large. Try a smaller repository.")
        key = secrets.token_hex(32)
        if len(self.entries) >= 16:
            _, (_, _, timer) = self.entries.popitem(last=False)
            timer.cancel()
        timer = asyncio.get_running_loop().call_later(TTL, self.entries.pop, key, None)
        self.entries[key] = owner, encoded, timer
        workspace = bundle["workspace"]
        workspace["created"] = report["analysis"]["created"]
        workspace["index"] = report["sections"]["intelligence"]["index"]
        workspace["ml"]["reason"] = "Experimental model scoring requires the local app. Static checks are available."
        # Preserve the optional cloud cookie and capability, separate from the review key.
        reply = Response(services.render("workspace", workspace, "json"), media_type="application/json")
        reply.headers["X-Arclyn-Review"] = key
        for name in ("set-cookie", "x-arclyn-context"):
            if name in response.headers:
                reply.headers[name] = response.headers[name]
        return reply

    def read(self, owner, key):
        entry = self.entries.get(key)
        if not owner or not entry or entry[0] != owner:
            raise HTTPException(410, EXPIRED)
        return entry[1]

    def close(self):
        for _, _, timer in self.entries.values():
            timer.cancel()
        self.entries.clear()


def projection(report):
    sections = report["sections"]
    summary = dict(sections["architecture"], quality=sections["quality"], ml=sections["risk"],
                   references=sections["dependencies"].get("unresolved", []))
    return dict(snapshot=report["snapshot"], summary=summary, truncated=summary["truncation"],
                **sections["graph"])


def render(current, earlier, action, node, target, depth, format, download):
    report = json.loads(current)
    idx = projection(report)
    comparison = None
    if earlier:
        base = json.loads(earlier)
        if (base["repository"].casefold() != report["repository"].casefold()
                or base["snapshot"] == report["snapshot"]):
            raise HTTPException(409, "Choose a different revision of the same repository.")
        comparison = insights.compare(projection(base), idx)
    if action == "graph":
        return insights.graph(idx, node, target, depth)
    if action in ("compare", "reports/comparison") and not comparison:
        raise HTTPException(422, "Choose an earlier revision first.")
    if action == "compare":
        return comparison
    section = action.removeprefix("reports/")
    available = report["sections"]
    if section == "impact" and not node:
        raise HTTPException(422, "Choose a node first.")
    if node and section in ("impact", "complete"):
        available["impact"] = insights.graph(idx, node)
    if comparison:
        available["comparison"] = comparison
    if section != "complete":
        if section not in available:
            raise HTTPException(404)
        report["sections"] = {section: available[section]}
    report.pop("impact", None)
    report["section"] = section
    report["brief"] = brief.project(report, section, idx)
    title = "arclyn-" + section + "-" + report["snapshot"][:12]
    data = services.render(title, report, format)
    if len(data) > MAX_OUTPUT:
        raise HTTPException(413, "Choose a smaller report section.")
    headers = {"Content-Disposition": f'attachment; filename="{title}.{format}"'} if download else {}
    return Response(data, media_type=MEDIA[format], headers=headers)


@router.get("/{action:path}")
async def review(request: Request, action: str, node: str | None = Query(None, max_length=2048),
                 target: str | None = Query(None, max_length=2048), depth: int = Query(3, ge=1, le=12),
                 format: services.Format = "json", download: bool = False):
    if action not in ("graph", "compare") and not action.startswith("reports/"):
        raise HTTPException(404)
    pool = request.app.state.reviews
    owner = tab(request)
    current = pool.read(owner, request.headers.get("X-Arclyn-Review"))
    key = request.headers.get("X-Arclyn-Baseline")
    earlier = pool.read(owner, key) if key else None
    now = time.monotonic()
    while pool.recent and pool.recent[0] <= now - 60:
        pool.recent.popleft()
    if pool.busy or len(pool.recent) >= 120:
        raise HTTPException(429, "Report service busy. Retry shortly.")
    pool.busy = True
    pool.recent.append(now)
    try:
        return await asyncio.to_thread(render, current, earlier, action, node, target, depth, format, download)
    finally:
        pool.busy = False
