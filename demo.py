"""One fixed, shared public example per UTC hour. No access to arbitrary tasks."""

import hashlib
from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

import runtime as rt
from console import WEB

ORIGIN = "https://agentops-by-anuj.sincerefern65.chatgpt.site"
PROMPT = (
    "Checkout requests time out during busy periods. The database connection pool "
    "is full. Which two measurements can distinguish a pool problem from a slow "
    "payment service? Explain in two short plain-English sentences without jargon."
)
PREFIX = "public-demo-v1:"
router = APIRouter(prefix="/demo", tags=["Public example"])


@router.get("", include_in_schema=False)
def walkthrough():
    return FileResponse(WEB / "demo.html", headers={"X-Frame-Options": "DENY"})


@router.post("/runs", status_code=202)
def launch():
    """The server chooses the input. Concurrent visitors get the same run."""
    if rt.model == "rules":
        raise HTTPException(503, "Live inference is disabled")
    version_tag = hashlib.sha256(rt.version.encode()).hexdigest()
    with rt.pool.connection() as db:
        key = db.execute(
            "SELECT %s::text || floor(extract(epoch FROM now()) / 3600)::text AS key",
            (PREFIX + version_tag + ":",),
        ).fetchone()["key"]
        row = db.execute(
            """INSERT INTO runs(request_key,prompt,version)
               VALUES (%s,%s,%s) ON CONFLICT(request_key) DO NOTHING RETURNING id""",
            (key, PROMPT, rt.version),
        ).fetchone()
        if row:
            return {"id": row["id"], "shared": False}
        row = db.execute(
            "SELECT id FROM runs WHERE request_key=%s AND version=%s AND prompt=%s",
            (key, rt.version, PROMPT),
        ).fetchone()
        if not row:
            raise HTTPException(503, "Example unavailable")
        return {"id": row["id"], "shared": True}


@router.get("/runs/{run_id}")
def progress(run_id: UUID):
    with rt.pool.connection() as db:
        row = db.execute(
            """SELECT status, attempts, state ? 'category' AS classified,
                   CASE WHEN status='succeeded' THEN state->>'advice' END AS advice,
                   CASE WHEN status='succeeded' THEN state->>'engine' END AS engine,
                   extract(epoch FROM finished-created) AS seconds, finished
               FROM runs WHERE id=%s AND starts_with(request_key,%s)
                   AND version=%s AND prompt=%s AND created > now()-interval '2 hours'""",
            (run_id, PREFIX, rt.version, PROMPT),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Unknown example")
        return row


def attach(app):
    app.include_router(router)
    app.add_middleware(
        CORSMiddleware, allow_origins=[ORIGIN], allow_methods=["GET", "POST"]
    )
