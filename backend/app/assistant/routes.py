"""Capability-bound local assistant. A capability stays out of URLs and logs."""
import asyncio
import json
import re
from time import perf_counter
from pathlib import Path, PurePosixPath
from threading import BoundedSemaphore
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool

from ..redaction import redact_sensitive_text
from ..repository import RepositoryResourceError
from ..workspace import WorkspaceRequest, checked_analysis
from . import store
from . import conversation as dialogue
from ..workspace import SourceFile
from .chunks import Collector, DOCUMENTS, digest
from .provider import generate, providers
from .languages import Snippet, adapter
from .retrieval import evidence, retrieve
from .router import route
from .vectors import BGE, Concepts, Offline

Key = Annotated[str, Header(alias="X-Index-Key", pattern=r"^[a-f0-9]{64}$")]
LIMIT = BoundedSemaphore(2)


def local(request: Request):
    host = request.headers.get("host", "")
    origin = request.headers.get("origin")
    if request.url.hostname not in {"127.0.0.1", "localhost", "::1"} or (
            origin and origin != f"{request.url.scheme}://{host}"):
        raise HTTPException(403, "Local same-origin access required.")


router = APIRouter(prefix="/ai", tags=["Local assistant"], dependencies=[Depends(local)])


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class IndexedFile(Input):
    path: str = Field(min_length=3, max_length=255)
    source: str = Field(max_length=500_000, pattern=r"^[^\x00]*$")

    @field_validator("path")
    @classmethod
    def allowed(cls, value):
        from ..workspace import SourceFile
        if PurePosixPath(value).name.lower() not in DOCUMENTS:
            return SourceFile.relative_python(value)
        SourceFile.relative_python(value + ".py")
        return value


class IndexRequest(WorkspaceRequest):
    files: list[IndexedFile] | None = Field(None, min_length=1, max_length=500)
    embedding: Literal["concepts", "bge"] = "concepts"
    expected_snapshot: str | None = Field(None, pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$")


class Search(Input):
    question: str = Field(min_length=2, max_length=600)
    mode: Literal["semantic", "keyword", "hybrid"] = "hybrid"
    limit: int = Field(default=5, ge=1, le=10)
    snapshot: str | None = Field(None, pattern=r"^(?:[a-f0-9]{40}|[a-f0-9]{64})$")
    embedding: Literal["concepts","bge"] | None = None
    path: str | None = Field(None,min_length=1,max_length=255)
    symbol: str | None = Field(None,min_length=1,max_length=300)

    @field_validator("question")
    @classmethod
    def safe(cls, value):
        if len(value.strip()) < 2 or "\x00" in value:
            raise ValueError("Enter a question")
        return redact_sensitive_text(value.strip())


class Question(Search):
    routing: Literal["automatic","deterministic","generative"] = "automatic"
    conversation: str | None = Field(None,pattern=r"^[a-f0-9]{64}$")
    model: Literal["coder", "small", "ollama"] = "coder"
    limit: int = Field(default=5, ge=1, le=5)


class Result(BaseModel):
    status: str
    evidence: list[dict]
    links: list[str]
    metadata: dict


def status(index, expected=None):
    return dict(snapshot=index["snapshot"], repository=index["repository"], provider=index["provider"],
                schema=index.get("schema","legacy"),created=index.get("created"),version=index["version"],
                chunks=len(index["parts"]), reused=index["reused"], stale=store.stale(index, expected),
                truncated=index["truncated"], failed=index["failed"], skipped=index["skipped"])


@router.post("/index")
def create(body: IndexRequest, previous: Annotated[str | None, Header(alias="X-Previous-Key",
           pattern=r"^[a-f0-9]{64}$")] = None) -> dict:
    """Build a new snapshot. Optionally reuse unchanged vectors from an authorized index."""
    if not LIMIT.acquire(blocking=False):
        raise HTTPException(429, "Indexing busy.")
    try:
        old = store.get(previous) if previous else None
        collector = Collector()
        report = checked_analysis(body, collector)
        if body.expected_snapshot and body.expected_snapshot != report["repository"]["commit_sha"]:
            raise HTTPException(409, "Snapshot changed. Analyze again before indexing.")
        parts = collector.finish(report)
        if not parts:
            raise HTTPException(422, "No indexable source.")
        provider = BGE() if body.embedding == "bge" else Concepts()
        index = store.build(report, parts, provider, old if old and not store.stale(old) else None)
        index["configuration"]=dict(polyglot=body.polyglot,experimental=body.experimental)
        key = store.save(index)
        return dict(key=key, identity=digest(key)[:10], **status(index))
    except RepositoryResourceError:
        raise HTTPException(413, "Too many source chunks. Select a smaller folder.") from None
    except Offline:
        raise HTTPException(503, "Local BGE unavailable. Start it or select lightweight indexing.") from None
    finally:
        LIMIT.release()


@router.get("/index")
def inspect(key: Key, snapshot: str | None = None) -> dict:
    return dict(identity=digest(key)[:10], **status(store.get(key), snapshot))


@router.delete("/index")
def delete(key: Key) -> dict:
    store.clear(key, True)
    return {"deleted": True}


@router.get("/source/{part_id}")
def source(key: Key, part_id: int) -> dict:
    index = store.get(key)
    if not 0 <= part_id < len(index["parts"]):
        raise HTTPException(404, "No such reference.")
    return evidence(index, index["parts"][part_id])


@router.get("/models")
async def models() -> dict:
    items = providers()
    states = await asyncio.gather(*(m.state() for m in items.values()))
    return {k: dict(model=m.model, available=state=="available", state=state, endpoint=m.url)
            for (k, m), state in zip(items.items(), states)}


@router.post("/syntax")
def syntax(body: Snippet):
    if not LIMIT.acquire(blocking=False):
        raise HTTPException(429, "Parser busy.")
    try:
        return adapter.parse(body)
    finally:
        LIMIT.release()


@router.get("/conversation")
def conversation(key: Key,chat: Annotated[str | None,Header(alias="X-Conversation-Key",pattern=r"^[a-f0-9]{64}$")]=None) -> list[dict]:
    return store.history(key,chat=chat)


@router.post("/conversation")
def new_conversation(key:Key) -> dict:
    return {"conversation":store.new_chat(key)}


@router.delete("/conversation")
def clear(key: Key,chat: Annotated[str | None,Header(alias="X-Conversation-Key",pattern=r"^[a-f0-9]{64}$")]=None) -> dict:
    store.clear(key,chat=chat)
    return {"cleared": True}


@router.get("/evaluation")
def results() -> dict:
    root = Path(__file__).resolve().parents[3]/"artifacts/evaluations"
    return {n: json.loads((root/f"{n}.json").read_bytes())
            for n in ("retrieval-results", "phase6-reliability", "answer-evaluation",
                      "advanced-ml", "final-ml", "phase20-review", "final-intelligence", "final-scale")
            if (root/f"{n}.json").is_file()}


def lookup(body, key, answer=False):
    started=perf_counter()
    if not LIMIT.acquire(blocking=False):
        raise HTTPException(429, "Search busy. Try again.")
    try:
        index = store.get(key)
        if store.stale(index, body.snapshot):
            raise HTTPException(409, "Index is stale. Rebuild for this snapshot.")
        if body.embedding and index["provider"]!={"concepts":Concepts.name,"bge":BGE.name}[body.embedding]:
            raise HTTPException(409,"Embedding mismatch. Select or create a compatible index.")
        query = body.question
        scoped = []
        direct = None
        if answer:
            epoch, previous = store.context(key,body.conversation)
        if body.path or body.symbol:
            scoped=[p for p in index["parts"] if (not body.path or p["path"]==body.path)
                    and (not body.symbol or p["symbol"]==body.symbol)]
            if not scoped:
                raise HTTPException(404,"Selected source not found.")
        if answer:
            direct,query=dialogue.resolve(index,body,previous,scoped)
        elif scoped:
            query+=" ("+" ".join(filter(None,[body.symbol,body.path]))+")"
        result = direct or retrieve(index, query, body.mode, body.limit)
        if not direct and (body.path or body.symbol) and result["status"]=="found":
            primary=next((p for p in result["evidence"] if any(s["id"]==p["id"] for s in scoped)),None)
            primary=primary or evidence(index,scoped[0])
            result["evidence"]=([primary]+[p for p in result["evidence"] if p["id"]!=primary["id"]
                and not (body.path and p["path"]!=body.path and p["symbol"]==primary["symbol"])])[:body.limit]
        result["started"]=started
        result["metadata"]=dict(snapshot=index["snapshot"],index=digest(key)[:10],embedding=index["provider"],
                                retrieval=body.mode,retrieval_ms=round((perf_counter()-started)*1000,3))
        if answer:
            result.update(epoch=epoch, query=query)
            if not direct:
                route(index, query, result, body.limit)
            result["metadata"].update(scope=result.get("scope","source"),retrieval_used=not bool(direct))
            if body.routing=="generative" and result.get("scope") not in {"conversation","general"}:
                if result.get("static"):
                    result["facts"]=result.pop("static")
            elif body.routing=="deterministic" and not result.get("static"):
                result["static"]=result.get("facts")
                if not result["static"] and result["status"]=="found":
                    result.update(status="insufficient",evidence=[],links=[])
        return result
    except Offline:
        raise HTTPException(503, "Embedding service unavailable. Try keyword search.") from None
    finally:
        LIMIT.release()


@router.post("/search", response_model=Result)
def search(body: Search, key: Key):
    return lookup(body, key)


async def events(body, key, result):
    meta=result["metadata"]
    sources = [{k: p[k] for k in ("id", "symbol", "path", "kind", "start", "end", "node")}
               for p in result["evidence"]]
    turn = dict(question=body.question, model=body.model, status=result["status"],
                sources=sources, links=result["links"], intent=result["intent"],metadata=meta)
    text = result.get("static") or ""
    if result["status"]=="insufficient":
        text = ("I couldn’t verify that claim in the indexed spans. Check the revision or try an exact file path and symbol. "
                "For a project-wide review, ask “What should I improve?”")
    elif result["status"]=="ambiguous":
        text = "More than one definition matches. Choose a file from the sources below and include its path."
    meta.update(routing=body.routing,requested_model=body.model,evidence_count=len(sources),
                limit=body.limit,context_characters=sum(len(p["text"]) for p in result["evidence"]),
                graph_nodes=list(dict.fromkeys(p["node"] for p in sources if p["node"])),
                generation_model=getattr(providers()[body.model],"model",body.model) if not text and result["status"]=="found" else None,
                method="retrieval" if result["status"]!="found" else "static" if text else "mixed" if result.get("facts") else "generated",
                generation_ms=0,limitations="Static links may be incomplete. Verify generated claims against source.")
    if text:
        turn["model"] = "static"
    elif result["status"]=="found":
        meta["limitations"]="Unverified model interpretation. Even cited claims can contradict the source."
        meta["verification"]="unverified"
    yield dict(event="evidence", **turn)
    if text:
        yield dict(event="text", text=text)
    elif result["status"] == "found":
        if not LIMIT.acquire(blocking=False):
            yield dict(event="error", message="Local inference busy. Try again.")
            return
        try:
            begin=perf_counter()
            async for delta in generate(providers()[body.model], result["query"], result):
                meta.setdefault("first_text_ms",round((perf_counter()-begin)*1000,3))
                text += delta
                yield dict(event="text", text=delta)
            meta["generation_ms"]=round((perf_counter()-begin)*1000,3)
        except Offline:
            yield dict(event="error", message="Model unavailable or timed out. Retrieved sources remain available.")
            return
        finally:
            LIMIT.release()
    if text and not re.search(r"\w",re.sub(r"\[(?:\d+|unverified)\]", "",text)):
        text = "The model supplied no explanation. Inspect the retrieved sources."
        turn["status"] = "incomplete"
    turn["answer"] = text
    turn["resolved_question"] = result["query"]
    turn["citations"] = [] if result.get("scope")=="general" else sorted({int(n) for n in re.findall(r"(?<![\w\]])\[(\d{1,2})\]",text)
                                if 1 <= int(n) <= len(sources)})
    meta.update(citation_count=len(turn["citations"]),total_ms=round((perf_counter()-result["started"])*1000,3))
    turn["selection"]=dict(path=body.path,symbol=body.symbol)
    if key is None:
        yield dict(event="done", **turn)
        return
    try:
        await run_in_threadpool(store.history, key, turn, result["epoch"],body.conversation)
    except HTTPException:
        yield dict(event="error", message="Conversation changed. Reload before retrying.")
        return
    yield dict(event="done", **turn)


@router.post("/ask")
async def ask(body: Question, key: Key) -> dict:
    result = await run_in_threadpool(lookup, body, key, True)
    async for item in events(body, key, result):
        if item["event"] == "error":
            raise HTTPException(503, item["message"])
        if item["event"] == "done":
            return item
    raise HTTPException(503, "No answer.")


@router.post("/regenerate")
async def regenerate(key:Key,chat: Annotated[str | None,Header(alias="X-Conversation-Key",pattern=r"^[a-f0-9]{64}$")]=None) -> dict:
    _,last=await run_in_threadpool(store.context,key,chat)
    if not last or "metadata" not in last:
        raise HTTPException(409,"No replayable turn.")
    meta=last["metadata"]
    return await ask(Question(question=last["question"],model=meta["requested_model"],mode=meta["retrieval"],
        limit=meta.get("limit",5),routing=meta["routing"],conversation=chat,snapshot=meta["snapshot"],**last["selection"]),key)


@router.post("/stream", response_class=StreamingResponse)
async def stream(body: Question, key: Key):
    """Newline-delimited JSON events. Disconnect to cancel generation."""
    result = await run_in_threadpool(lookup, body, key, True)

    async def lines():
        async for item in events(body, key, result):
            yield json.dumps(item) + "\n"
    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


class TemporaryQuestion(Question):
    attachment: SourceFile | None = None


def temporary(body):
    """Build only an in-memory view. No index or chat is saved."""
    started=perf_counter()
    if body.snapshot or body.conversation or body.path or body.symbol or body.embedding:
        raise HTTPException(422,"Temporary questions do not accept saved context.")
    if not LIMIT.acquire(blocking=False):
        raise HTTPException(429,"Analysis busy. Retry shortly.")
    try:
        question=body.question
        if body.attachment:
            if len(body.attachment.source.encode())>24000:
                raise HTTPException(413,"Attachment limit is 24 KB.")
            collector=Collector()
            report=checked_analysis(WorkspaceRequest(files=[body.attachment],polyglot=True),collector)
            parts=collector.finish(report)
            if not parts:
                raise HTTPException(422,"No source spans in this file.")
            index=store.build(report,parts,Concepts())
            scoped=[] if not re.search(r"\b(this|selected|attached) (file|code)\b",question,re.I) else parts[:1]
            if scoped and dialogue.normalize(question) in {"explain this file","explain this attached file","explain the attached file","summarize this file"}:
                result,query=dialogue.summary(index,"file",body.limit,scoped[0]),question
            else:
                result,query=dialogue.resolve(index,body,None,scoped)
            if not result:
                result=retrieve(index,query,body.mode,body.limit)
                route(index,query,result,body.limit)
            if body.routing=="deterministic" and not result.get("static"):
                result["static"]=result.get("facts")
                if not result["static"]:
                    result["status"]="insufficient"
            elif body.routing=="generative" and result.get("static") and result["evidence"]:
                result["facts"]=result.pop("static")
            question=query
        else:
            result=dialogue.general(question,body.routing) or dialogue.simple("clarification",
                "To answer about a project, analyze and save a revision first. You can also attach one source file or ask a general coding question.")
        result.update(query=question,started=started,metadata=dict(scope=result.get("scope","attachment"),
                      retrieval=body.mode,embedding="concepts-v1" if body.attachment else None,
                      temporary=True,retrieval_ms=round((perf_counter()-started)*1000,3)))
        return result
    finally:
        LIMIT.release()


@router.post("/general",response_class=StreamingResponse)
async def general(body: TemporaryQuestion):
    result=await run_in_threadpool(temporary,body)
    async def frames():
        async for item in events(body,None,result):
            yield json.dumps(item)+"\n"
    return StreamingResponse(frames(),media_type="application/x-ndjson")
