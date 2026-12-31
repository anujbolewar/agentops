"""Read models for the operations console. Keep incident content behind API auth."""

from pathlib import Path
from typing import Literal

from fastapi import Query
from fastapi.responses import FileResponse

import runtime as rt

WEB = Path(__file__).with_name("web")


def index():
    return FileResponse(
        WEB / "index.html",
        headers={
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            "Referrer-Policy": "no-referrer",
        },
    )


def summary(hours: Literal["1", "24", "168"] = "24"):
    """No prompts, model configuration, worker names or run identifiers."""
    with rt.pool.connection() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        stats = db.execute(
            """
            SELECT now() AS observed,
              count(*) FILTER (WHERE status='succeeded') AS succeeded,
              count(*) FILTER (WHERE status='failed') AS failed,
              count(*) FILTER (WHERE cached) AS cached,
              count(*) AS total,
              percentile_cont(.95) WITHIN GROUP (ORDER BY extract(epoch FROM finished-created)*1000)
                FILTER (WHERE NOT cached AND status='succeeded') AS p95,
              (SELECT count(*) FROM workers WHERE seen>now()-%s*interval '1 second') AS workers,
              (SELECT count(*) FROM runs WHERE version=%s AND status IN ('queued','running')) AS outstanding
            FROM runs WHERE version=%s AND created >= now()-%s*interval '1 hour'
        """,
            (rt.lease, rt.version, rt.version, int(hours)),
        ).fetchone()
        buckets = db.execute(
            """
            WITH bounds AS (
                SELECT now()-%s*interval '1 hour' AS origin, %s*interval '1 hour'/24 AS step
            ), counts AS (
                SELECT date_bin(step,created,origin) AS bucket, count(*) AS submitted,
                       count(*) FILTER(WHERE status='failed') AS failed
                FROM runs,bounds WHERE version=%s AND created>=origin AND created<now() GROUP BY 1
            )
            SELECT origin+step*i AS ts, coalesce(submitted,0) AS submitted,
                   coalesce(failed,0) AS failed
            FROM bounds CROSS JOIN generate_series(0,23) AS i
            LEFT JOIN counts ON bucket=origin+step*i ORDER BY i
        """,
            (int(hours), int(hours), rt.version),
        ).fetchall()
        return {
            "stats": stats,
            "buckets": buckets,
            "mode": "demo" if rt.model == "rules" else "model",
        }


def recent(limit: int = Query(40, ge=1, le=100)):
    with rt.pool.connection() as db:
        return db.execute(
            """
            SELECT id,left(prompt,160) AS prompt,status,attempts,cached,created,
              extract(epoch FROM finished-created)*1000 AS duration
            FROM runs WHERE version=%s ORDER BY created DESC,id DESC LIMIT %s
        """,
            (rt.version, limit),
        ).fetchall()
