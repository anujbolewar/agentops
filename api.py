import json
import os
import secrets
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.security import APIKeyHeader
from fastapi.staticfiles import StaticFiles
from prometheus_client import CollectorRegistry, Gauge, generate_latest
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field
from redis.exceptions import RedisError

import console
import demo
import runtime as rt


@asynccontextmanager
async def lifespan(app):
    rt.start()
    try:
        yield
    finally:
        rt.pool.close()


app = FastAPI(title="AgentOps", version="0.2", lifespan=lifespan)
token = os.environ["API_KEY"]
if len(token) < 16:
    raise ValueError("Set a strong API_KEY")


def auth(key: str = Depends(APIKeyHeader(name="X-API-Key"))):
    if not secrets.compare_digest(key.encode(), token.encode()):
        raise HTTPException(401, "Invalid key")


demo.attach(app)
app.get("/", include_in_schema=False)(console.index)
app.mount("/assets", StaticFiles(directory=console.WEB), name="assets")
app.get("/summary")(console.summary)
app.get("/runs", dependencies=[Depends(auth)])(console.recent)


@app.middleware("http")
async def privacy(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


class Task(BaseModel):
    prompt: str = Field(min_length=1, max_length=4096, pattern=r"\S")


@app.get("/ready")
def ready():
    with rt.pool.connection() as db:
        db.execute("SELECT 1")
    rt.cache.ping()
    return {"ok": True}


@app.post("/runs", dependencies=[Depends(auth)], status_code=202)
def submit(
    task: Task, idempotency_key: str | None = Header(None, min_length=1, max_length=128)
):
    if idempotency_key and idempotency_key.startswith(demo.PREFIX):
        raise HTTPException(422, "Reserved idempotency key")
    try:
        count = rt.cache.eval(
            """local n=redis.call('INCR',KEYS[1])
        if n==1 then redis.call('EXPIRE',KEYS[1],60) end return n""",
            1,
            "submissions",
        )
        if count > int(os.getenv("RPM", "600")):
            raise HTTPException(429, "Submission limit reached")
        hit = rt.cache.get(rt.cache_key(task.prompt))
    except RedisError:
        raise HTTPException(503, "Quota service unavailable") from None
    with rt.pool.connection() as db:
        row = db.execute(
            """INSERT INTO runs(request_key,prompt,version,status,state,cached,finished)
           VALUES (%s,%s,%s,%s,%s,%s,CASE WHEN %s THEN now() END)
           ON CONFLICT(request_key) DO NOTHING RETURNING id,status,cached""",
            (
                idempotency_key,
                task.prompt,
                rt.version,
                "succeeded" if hit else "queued",
                Jsonb(json.loads(hit or "{}")),
                bool(hit),
                bool(hit),
            ),
        ).fetchone()
        if not row:
            row = db.execute(
                """SELECT id,status,cached FROM runs
              WHERE request_key=%s AND prompt=%s AND version=%s""",
                (idempotency_key, task.prompt, rt.version),
            ).fetchone()
            if not row:
                raise HTTPException(409, "Key already used for another input")
        return row


@app.get("/runs/{run_id}", dependencies=[Depends(auth)])
def read(run_id: UUID):
    with rt.pool.connection() as db:
        row = db.execute(
            """SELECT id,prompt,status,state,attempts,owner,error,cached,created,finished
                          FROM runs WHERE id=%s""",
            (run_id,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Unknown run")
        return row


@app.get("/metrics", include_in_schema=False)
def metrics():
    registry = CollectorRegistry()
    runs = Gauge(
        "agentops_runs", "Runs by current status", ["status"], registry=registry
    )
    with rt.pool.connection() as db:
        for status in ("queued", "running", "succeeded", "failed"):
            runs.labels(status).set(0)
        for row in db.execute("SELECT status,count(*) AS n FROM runs GROUP BY status"):
            runs.labels(row["status"]).set(row["n"])
        stats = db.execute(
            """SELECT count(*) FILTER(WHERE cached) AS cache_hits,
           count(*) FILTER(WHERE attempts>1) AS retried,
           (SELECT count(*) FROM workers WHERE seen>now()-%s*interval '1 second') AS workers,
           coalesce(percentile_cont(.95) WITHIN GROUP (ORDER BY extract(epoch FROM finished-created))
           FILTER(WHERE finished>now()-interval '5 minutes' AND NOT cached),0) AS p95_seconds FROM runs""",
            (rt.lease,),
        ).fetchone()
        for name, value in stats.items():
            Gauge("agentops_" + name, name, registry=registry).set(value)
    return Response(generate_latest(registry), media_type="text/plain; version=0.0.4")
