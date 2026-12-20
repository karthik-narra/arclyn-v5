"""Immutable, capability-scoped snapshots. No client supplied filesystem paths."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import secrets
import sqlite3
import os
from datetime import datetime,timezone

from fastapi import HTTPException

from .chunks import digest
from .vectors import PROVIDERS, embed

DIRECTORY = Path(os.getenv("CODEGRAPH_STORAGE", Path(__file__).resolve().parents[3] / ".codegraph"))
VERSION = 1
SCHEMA = "span-graph-v2"


@contextmanager
def database():
    db = DIRECTORY / "assistant.sqlite"
    for p in [*DIRECTORY.parents, DIRECTORY, db, *(Path(str(db)+s) for s in ("-journal", "-wal", "-shm"))]:
        if p.is_symlink() or getattr(p, "is_junction", lambda: False)():
            raise HTTPException(503, "Unsafe local storage.")
    try:
        DIRECTORY.mkdir(mode=0o700, exist_ok=True)
    except OSError:
        raise HTTPException(503, "Cannot access local storage. Check space and permissions.") from None
    with closing(sqlite3.connect(db)) as conn, conn:
        if os.name != "nt":
            db.chmod(0o600)
        conn.execute("PRAGMA secure_delete=ON")
        conn.execute("CREATE TABLE IF NOT EXISTS snapshots (id TEXT PRIMARY KEY, data TEXT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS turns (id TEXT, payload TEXT)")
        conn.execute("CREATE TABLE IF NOT EXISTS revisions (id TEXT PRIMARY KEY, epoch INTEGER NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS chats (id TEXT PRIMARY KEY, owner TEXT NOT NULL)")
        yield conn


def build(report, parts, provider, previous=None):
    if previous and (previous.get("schema")!=SCHEMA or previous["repository"]!=(report["repository"]["url"] or "local")):
        previous=None
    vectors, reused = embed(parts, provider, previous)
    summary = {k:v for k,v in report.items() if k not in ("sources","nodes","edges")}
    return dict(version=VERSION, snapshot=report["repository"]["commit_sha"],
                schema=SCHEMA,created=datetime.now(timezone.utc).isoformat(),summary=summary,
                encoder=provider.name,dimensions=384 if provider.name.startswith("bge") else None,
                repository=report["repository"]["url"] or "local", provider=provider.name,
                parts=parts, vectors=vectors, reused=reused, edges=report["edges"],
                nodes=report["nodes"], truncated=report["truncation"],
                failed=report["metrics"]["failed_files"], skipped=report["metrics"]["skipped_files"])


def save(index):
    payload = json.dumps(index, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(payload.encode()) > 32_000_000:
        raise HTTPException(413, "Index too large. Select a smaller project.")
    key = secrets.token_hex(32)
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT count(*) FROM snapshots").fetchone()[0] >= 20:
            raise HTTPException(409, "Local limit of 20 indexes reached. Remove an unused index.")
        db.execute("INSERT INTO snapshots VALUES (?,?)", (digest(key), payload))
    return key


def get(key):
    with database() as db:
        row = db.execute("SELECT data FROM snapshots WHERE id=?", (digest(key),)).fetchone()
    if row is None:
        raise HTTPException(404, "Index unavailable. Create an index first.")
    try:
        index = json.loads(row[0])
        report = index.get("summary")
        if report is not None:
            if report["repository"]["commit_sha"] != index["snapshot"]:
                raise ValueError
            files = {f["path"]: f for f in report["files"] if f["status"] == "success"}
            for i, part in enumerate(index["parts"]):
                if (part["id"] != i or part["snapshot"] != index["snapshot"]
                        or part["repository"] != index["repository"] or part["start"] < 1
                        or part["end"] != part["start"] + part["text"].count("\n")
                        or digest(part["text"]) != part["hash"] or part["vector"] not in index["vectors"]):
                    raise ValueError
                # Config and documentation chunks can be outside the parsed source list.
                if part["kind"] not in {"Config", "Documentation"}:
                    file = files[part["path"]]
                    last = file["statistics"].get("total_lines", part["end"])
                    if part["end"] > last:
                        # Older collectors included split's trailing empty item. Normalize
                        # only an otherwise valid span in memory, preserving the saved row.
                        if part["end"] != last + 1 or not part["text"].endswith("\n") or part["start"] > last:
                            raise ValueError
                        part["end"] = last
                        part["text"] = part["text"][:-1]
                        part["hash"] = digest(part["text"])
        return index
    except (ValueError, LookupError, TypeError, AttributeError, RecursionError):
        raise HTTPException(409, "Damaged snapshot. Rebuild the index from the original files.") from None


def stale(index, expected=None):
    return (index["version"] != VERSION or index["provider"] not in PROVIDERS or
            index.get("schema",SCHEMA)!=SCHEMA or index.get("encoder",index["provider"])!=index["provider"] or
            bool(expected and index["snapshot"] != expected))


def new_chat(key):
    token=secrets.token_hex(32)
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        owner=digest(key)
        if not db.execute("SELECT 1 FROM snapshots WHERE id=?",(owner,)).fetchone():
            raise HTTPException(404,"Unknown index.")
        if db.execute("SELECT count(*) FROM chats WHERE owner=?",(owner,)).fetchone()[0]>=12:
            raise HTTPException(409,"Conversation limit reached.")
        db.execute("INSERT INTO chats VALUES (?,?)",(digest(token),owner))
    return token


def identity(db,key,chat):
    owner=digest(key)
    if not chat:
        return owner
    uid=digest(chat)
    if not db.execute("SELECT 1 FROM chats WHERE id=? AND owner=?",(uid,owner)).fetchone():
        raise HTTPException(404,"Unknown conversation.")
    return uid


def context(key,chat=None):
    with database() as db:
        uid=identity(db,key,chat)
        row = db.execute("SELECT COALESCE(r.epoch,0), (SELECT payload FROM turns WHERE id=? "
                         "ORDER BY rowid DESC LIMIT 1) FROM snapshots s LEFT JOIN revisions r "
                         "ON r.id=? WHERE s.id=?", (uid,uid,digest(key))).fetchone()
        if row is None:
            raise HTTPException(404, "Unknown index.")
        return row[0], json.loads(row[1]) if row[1] else None


def history(key, turn=None, epoch=None,chat=None):
    with database() as db:
        # Read-only history and report requests can share a SQLite read lock.
        db.execute("BEGIN IMMEDIATE" if turn else "BEGIN")
        uid=identity(db,key,chat)
        if not db.execute("SELECT 1 FROM snapshots WHERE id=?", (digest(key),)).fetchone():
            raise HTTPException(404, "Unknown index.")
        if turn:
            row = db.execute("SELECT epoch FROM revisions WHERE id=?", (uid,)).fetchone()
            if epoch is not None and epoch != (row[0] if row else 0):
                raise HTTPException(409, "Conversation changed.")
            db.execute("INSERT INTO turns VALUES (?,?)", (uid, json.dumps(turn)))
            db.execute("DELETE FROM turns WHERE id=? AND rowid NOT IN "
                       "(SELECT rowid FROM turns WHERE id=? ORDER BY rowid DESC LIMIT 30)", (uid, uid))
        return [json.loads(x[0]) for x in db.execute("SELECT payload FROM turns WHERE id=? ORDER BY rowid", (uid,))]


def clear(key, delete_index=False,chat=None):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        uid=identity(db,key,chat)
        db.execute("DELETE FROM turns WHERE id=?", (uid,))
        if delete_index:
            db.execute("DELETE FROM turns WHERE id IN (SELECT id FROM chats WHERE owner=?)",(uid,))
            db.execute("DELETE FROM chats WHERE owner=?",(uid,))
            db.execute("DELETE FROM revisions WHERE id=?", (digest(key),))
            db.execute("DELETE FROM snapshots WHERE id=?", (digest(key),))
        elif chat:
            db.execute("DELETE FROM chats WHERE id=?",(uid,))
        else:
            db.execute("INSERT INTO revisions SELECT id,1 FROM snapshots WHERE id=? "
                       "ON CONFLICT(id) DO UPDATE SET epoch=epoch+1", (digest(key),))
