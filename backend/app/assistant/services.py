"""Snapshot-bound graph, inspection and export APIs for the local client."""
import asyncio
import csv
from datetime import datetime,timezone
import io
import json
import os
from threading import BoundedSemaphore
from time import perf_counter
from typing import Annotated,Literal
from zipfile import ZIP_DEFLATED,ZipFile

from fastapi import APIRouter,Depends,Header,HTTPException,Query,Response,Request
from pydantic import BaseModel,Field
from starlette.concurrency import run_in_threadpool

from ..ml import registry
from ..redaction import redact_analysis_payload
from . import store,insights,brief
from .routes import Key,local,status,models,Input,LIMIT
from .chunks import digest
from .vectors import Concepts,BGE

# A background health check must never occupy both application work slots.
PROBE_LIMIT = BoundedSemaphore(1)

router=APIRouter(prefix="/ai",tags=["Repository intelligence"],dependencies=[Depends(local)])
Previous=Annotated[str,Header(alias="X-Previous-Key",pattern=r"^[a-f0-9]{64}$")]
Chat=Annotated[str|None,Header(alias="X-Conversation-Key",pattern=r"^[a-f0-9]{64}$")]
Section=Literal["complete","architecture","graph","dependencies","quality","risk","impact","tests",
                "comparison","intelligence","languages","performance","security","conversation","evaluation"]
Format=Literal["json","csv","md","zip","pdf"]


class History(Input):
    keys:list[Annotated[str,Field(pattern=r"^[a-f0-9]{64}$")]]=Field(min_length=1,max_length=20)


class GraphView(BaseModel):
    snapshot:str
    relationships:list[str]
    components:list[list[str]]
    isolated:list[str]
    cycles:list[list[str]]
    metrics:list[dict]
    limitations:str
    root:str|None=None
    depth:int|None=None
    impact:dict[str,int]|None=None
    blast_radius:int|None=None
    affected_files:list[str]|None=None
    related_tests:list[str]|None=None
    incoming:list[dict]|None=None
    outgoing:list[dict]|None=None
    path:list[str]|None=None


@router.post("/history")
def history(body:History)->list[dict]:
    """Resolve only caller-owned capabilities. Never enumerate other saved projects."""
    items=[]
    for key in dict.fromkeys(body.keys):
        try:
            index=store.get(key)
        except HTTPException as exc:
            if exc.status_code!=404:
                raise
            items.append(dict(identity=digest(key)[:10],missing=True))
        else:
            items.append(dict(identity=digest(key)[:10],**status(index)))
    return items


@router.get("/snapshot")
def snapshot(key:Key)->dict:
    index=store.get(key)
    return dict(insights.summary(index),nodes=index["nodes"],edges=index["edges"],index=status(index))


@router.get("/compare")
def comparison(key:Key,previous:Previous)->dict:
    return insights.compare(store.get(previous),store.get(key))


@router.get("/graph",response_model=GraphView,response_model_exclude_none=True)
def graph(key:Key,node:str|None=None,target:str|None=None,depth:int=Query(3,ge=1,le=12),
          relationship:list[Literal["CALLS","INHERITS","DEPENDS_ON","IMPORTS","DEFINES","CONTAINS"]]|None=Query(None)):
    if target and not node:
        raise HTTPException(422,"Choose a starting node.")
    return insights.graph(store.get(key),node,target,depth,relationship)


@router.get("/symbols")
def symbols(key:Key,q:str=Query("",max_length=255),language:str|None=None,path:str|None=None,
            offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=200))->dict:
    idx=store.get(key)
    found=[{k:p[k] for k in ("id","node","language","path","symbol","kind","start","end")}
           for p in idx["parts"] if (not language or language==p["language"]) and
           (not path or path==p["path"]) and q.casefold() in (p["path"]+" "+p["symbol"]).casefold()]
    return dict(snapshot=idx["snapshot"],total=len(found),results=found[offset:offset+limit])


@router.get("/capabilities")
async def capabilities(key:Annotated[str|None,Header(alias="X-Index-Key",pattern=r"^[a-f0-9]{64}$")]=None,
                       probe:bool=False)->dict:
    """Opt-in real, bounded checks. A model alias must match before it is offered."""
    start=perf_counter()
    result=dict(checked_at=datetime.now(timezone.utc).isoformat(),api="available",
        analysis="not checked",graph="not checked",reports="not checked",rag="not checked",risk="not checked",
        embedding={"concepts":Concepts.name,"bge":BGE.name},retrieval=["keyword","semantic","hybrid"],
        routing=["automatic","deterministic","generative"],bge="not checked",models="not checked",
        index=None,scope="per request",index_limit=20,max_index_bytes=32000000)
    if key:
        idx=await run_in_threadpool(store.get,key)
        result["index"]=dict(status(idx),ready=not store.stale(idx),configuration=idx.get("configuration"),
                             requires_rebuild="When provider, embedding version, indexing options or source change")
    if probe:
        def smoke():
            from ..workspace import WorkspaceRequest,checked_analysis
            from .chunks import Collector
            from .retrieval import retrieve
            try:
                result["risk"]=registry.load()["report"]["model_version"]
            except Exception:
                result["risk"]="unavailable"
            try:
                collector=Collector()
                report=checked_analysis(WorkspaceRequest(files=[dict(path="sample.py",source="def probe_function(): return 1")]),collector)
                result["analysis"]="available"
                demo=store.build(report,collector.finish(report),Concepts())
                result["graph"]="available" if insights.graph(demo)["metrics"] else "degraded"
                result["rag"]="available" if retrieve(demo,"probe_function")["status"]=="found" else "degraded"
                result["reports"]="degraded"
                sample=sections(demo,None,None,"architecture",None,None)
                sample["brief"]=brief.project(sample,"architecture",demo)
                pdf=render("probe",sample,"pdf")
                if pdf.startswith(b"%PDF-") and pdf.rstrip().endswith(b"%%EOF"):
                    result["reports"]="available"
            except Exception:
                result["self_check"]="degraded"
        if not PROBE_LIMIT.acquire(blocking=False):
            raise HTTPException(429,"Health check already running. Refresh shortly.")
        try:
            if not LIMIT.acquire(blocking=False):
                raise HTTPException(429,"Service busy.")
            try:
                await run_in_threadpool(smoke)
            finally:
                LIMIT.release()
            # Bounded loopback status I/O does not need an analysis slot.
            from .provider import Local
            embedder=Local("bge",os.getenv("CODEGRAPH_EMBED_PORT","18081"))
            result["models"],result["bge"]=await asyncio.gather(models(),embedder.state())
        finally:
            PROBE_LIMIT.release()
    result["elapsed_ms"]=round((perf_counter()-start)*1000,3)
    return result


def sections(idx,key,chat,part,node,previous):
    info=insights.summary(idx)
    q=info["quality"]
    data={}
    full=part=="complete"
    def want(label):
        return full or part==label
    if want("architecture"):
        data["architecture"]={k:info[k] for k in ("metrics","repository","files","languages","truncation")}
    if want("graph"):
        data["graph"]=dict(nodes=idx["nodes"],edges=idx["edges"])
    if want("dependencies"):
        data["dependencies"]=dict(insights.graph(idx),unresolved=info.get("references",[]))
    if want("quality"):
        data["quality"]=q
    if want("risk"):
        data["risk"]=dict(info["ml"],target="Python SZZ association only. Scores are uncalibrated.")
    if want("impact"):
        if node:
            data["impact"]=insights.graph(idx,node)
        elif not full:
            raise HTTPException(422,"Impact requires a node.")
    if want("tests"):
        data["tests"]=dict(cases=insights.suggestions(idx),limit=200,coverage="Unknown. Review before running.")
    if want("languages"):
        data["languages"]=dict(counts=info["languages"],limits="Static parsing. Inferred names are not runtime bindings.")
    if want("performance"):
        data["performance"]=dict(duration_ms=info["duration_ms"],chunks=len(idx["parts"]),reuse=idx["reused"])
    if want("evaluation"):
        # Frozen evidence from artifacts/evaluations/final-review.json, independent of the current snapshot.
        data["evaluation"]={
            "Cohort":"Historical six-language fixture, 9 files, 12 answerable and 2 absent questions. These scores do not measure this repository.",
            "Qwen 0.5B pipeline":"10/12 strict, 11/12 grounded, 11/12 complete. One answer included an unsupported claim.",
            "Qwen 1.5B pipeline":"10/12 strict, 10/12 grounded, 11/12 complete. Two answers included unsupported claims.",
            "Interpretation":"Ten static answers per pipeline passed. Neither generated explanation passed strict review for either model. Both pipelines abstained twice. No independent human review.",
            "Reference":"CodeGraph-AI / artifacts/evaluations/final-review.json"}
    if want("security"):
        data["security"]=dict(findings=q["security_findings"],truncated=q["security_findings_truncated"],
                              scope="Python static checks only. Absence of findings is not security assurance.")
    if want("intelligence") or want("conversation"):
        turns=store.history(key,chat=chat) if key else []
        if want("intelligence"):
            data["intelligence"]=dict(index=status(idx),turns=[t.get("metadata") for t in turns])
        if part=="conversation":
            data["conversation"]=turns
    if part=="comparison" and not previous:
        raise HTTPException(422,"Comparison requires X-Previous-Key.")
    if want("comparison") and previous:
        data["comparison"]=insights.compare(store.get(previous),idx)
    warnings = []
    for field in ("failed_files", "skipped_files"):
        if info["metrics"].get(field):
            warnings.append(f'{info["metrics"][field]} {field.replace("_", " ")}')
    if idx["truncated"]:
        warnings.append("Graph truncated")
    if q["metrics"].get("findings_truncated"):
        warnings.append("Finding list truncated")
    if q["analysis_coverage"].get("analyzer_error_count"):
        warnings.append("Some checks failed")
    if info["ml"]["status"] in {"unavailable", "error"}:
        warnings.append("Experimental scoring unavailable")
    analysis = dict(created=idx.get("created"), origin=info["origin"], revision=info["repository"],
                    experimental=idx.get("configuration", {}).get("experimental"),
                    ml_status=info["ml"]["status"], warnings=warnings)
    return redact_analysis_payload(dict(schema_version=1, section=part, analysis=analysis,
        snapshot=idx["snapshot"],repository=idx["repository"],sections=data,
        limitations="Static evidence can miss dynamic behavior. Generated explanations require review."))


def render(title,data,fmt):
    if fmt=="pdf":
        return brief.pdf(data)
    if fmt=="json":
        return json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
    if fmt=="md":
        # Indented JSON avoids interpreting repository text as HTML, links or fences.
        text=json.dumps(data,ensure_ascii=False,indent=2)
        return ("# "+title+"\n\n    "+text.replace("\n","\n    ")+"\n").encode()
    if fmt=="csv":
        out=io.StringIO(newline="")
        writer=csv.writer(out,quoting=csv.QUOTE_ALL)
        writer.writerow(["field","value"])
        def cell(value):
            s=str(value)
            return "'"+s if s.lstrip(" \t\n\r\ufeff")[:1] in ("=","+","-","@") or s.startswith(("\t","\r","\n")) else s
        def flatten(path,v):
            if isinstance(v,(dict,list)) and v:
                for k,x in (v.items() if isinstance(v,dict) else enumerate(v)):
                    flatten(f"{path}/{k}",x)
            else:
                writer.writerow([cell(path),cell(v)])
        flatten("",data)
        return out.getvalue().encode("utf-8-sig")
    out=io.BytesIO()
    with ZipFile(out,"w",ZIP_DEFLATED) as archive:
        for ext in ("json","md","csv"):
            archive.writestr(title+"."+ext,render(title,data,ext))
    return out.getvalue()


@router.get("/reports/{section}")
def reports(section:Section,key:Key,chat:Chat=None,
            previous:Annotated[str|None,Header(alias="X-Previous-Key",pattern=r"^[a-f0-9]{64}$")]=None,
            node:str|None=None,format:Format="json",download:bool=False):
    """JSON preview by default. Complete bundles omit private conversation text."""
    if not LIMIT.acquire(blocking=False):
        raise HTTPException(429,"Report busy.")
    try:
        idx=store.get(key)
        data=sections(idx,key,chat,section,node,previous)
        data["brief"]=brief.project(data,section,idx)
        title="codegraph-"+section+"-"+idx["snapshot"][:12]
        headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}
        if download or format!="json":
            headers["Content-Disposition"]=f'attachment; filename="{title}.{format}"'
        media={"pdf":"application/pdf","json":"application/json","md":"text/markdown","csv":"text/csv","zip":"application/zip"}
        return Response(render(title,data,format),media_type=media[format],headers=headers)
    finally:
        LIMIT.release()


@router.get("/runtime")
async def runtime(request: Request, ollama: bool=False) -> dict:
    """Read the desktop supervisor or independently check standalone aliases."""
    pool = getattr(request.app.state, "runtime", None)
    if pool:
        info = dict(pool.snapshot(), session=request.app.state.desktop_session)
        if ollama:
            from .provider import providers
            adapter = providers()["ollama"]
            state = await adapter.state()
            info["models"]["ollama"] = dict(model=adapter.model,state=state,available=state=="available")
        return info
    from .provider import Local
    model_rows, bge = await asyncio.gather(
        models(), Local("bge", os.getenv("CODEGRAPH_EMBED_PORT", "18081")).state())
    return dict(managed=False, api="available", models=model_rows, bge=bge,
                checked_at=datetime.now(timezone.utc).isoformat())


@router.post("/runtime/{alias}")
async def select_local(alias: Literal["small","coder","bge"], request: Request) -> dict:
    """Request one fixed local profile. No command, path or port comes from the client."""
    pool = getattr(request.app.state, "runtime", None)
    if not pool:
        raise HTTPException(409, "Open Start-Arclyn.bat for supervised models.")
    if (request.headers.get("origin") != "http://"+request.headers.get("host","")
            or request.headers.get("x-arclyn-intent") != "select"
            or request.client is None or request.client.host != "127.0.0.1"):
        raise HTTPException(403,"Use the local desktop tab.")
    pool.select(alias)
    return pool.snapshot()
