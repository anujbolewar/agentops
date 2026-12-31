import hashlib
import os

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from redis import Redis

pool = ConnectionPool(
    os.environ["DATABASE_URL"],
    min_size=1,
    max_size=10,
    kwargs={"row_factory": dict_row},
    open=False,
)
cache = Redis.from_url(os.environ["REDIS_URL"], socket_timeout=2)
lease = int(os.getenv("LEASE_SECONDS", "15"))
run_timeout = int(os.getenv("RUN_TIMEOUT_SECONDS", "90"))
if lease < 3 or run_timeout < 1:
    raise ValueError("LEASE_SECONDS must be >= 3 and RUN_TIMEOUT_SECONDS >= 1")
model = os.environ["MODEL"]
if model != "rules" and not os.getenv("MODEL_URL"):
    raise ValueError("MODEL_URL is required for inference")
version = f"triage-v1:{model}:{os.getenv('MODEL_URL', '')}"


def cache_key(prompt):
    return hashlib.sha256(f"{version}|{prompt}".encode()).hexdigest()


def start():
    pool.open(wait=True)
    with pool.connection() as db:
        db.execute("SELECT pg_advisory_xact_lock(81238)")
        db.execute("""
        CREATE TABLE IF NOT EXISTS runs (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(), request_key text UNIQUE,
          prompt text NOT NULL, version text NOT NULL,
          status text DEFAULT 'queued', attempts int DEFAULT 0,
          owner text, deadline timestamptz DEFAULT now(),
          state jsonb DEFAULT '{}', cached boolean DEFAULT false,
          error text, created timestamptz DEFAULT now(), finished timestamptz
        );
        CREATE INDEX IF NOT EXISTS due ON runs(deadline,created)
          WHERE status IN ('queued','running');
        CREATE INDEX IF NOT EXISTS runs_recent ON runs(created DESC,id DESC);
        CREATE INDEX IF NOT EXISTS runs_finished ON runs(finished) WHERE finished IS NOT NULL;
        CREATE TABLE IF NOT EXISTS workers (name text PRIMARY KEY, seen timestamptz)
        """)


def claim(name):
    with pool.connection() as db:
        return db.execute(
            """
        WITH candidate AS (
          SELECT id FROM runs WHERE status IN ('queued','running')
            AND version=%s AND deadline<=now()
          ORDER BY deadline,created LIMIT 1 FOR UPDATE SKIP LOCKED
        )
        UPDATE runs r SET attempts=attempts+1, owner=%s,
          status='running', deadline=now()+%s*interval '1 second'
        FROM candidate c WHERE r.id=c.id RETURNING r.*
        """,
            (version, name, lease),
        ).fetchone()


def update(run, status, error=None):
    # Attempts are fencing tokens. Expired workers cannot publish results.
    delay = lease if status == "running" else 2 ** min(run["attempts"], 6)
    with pool.connection() as db:
        return db.execute(
            """
        WITH locked AS MATERIALIZED (
            SELECT id FROM runs WHERE id=%s FOR UPDATE
        )
        UPDATE runs SET state=%s, status=%s, error=%s,
          deadline=now()+%s*interval '1 second',
          finished=CASE WHEN %s IN ('failed','succeeded') THEN now() END
        WHERE id=(SELECT id FROM locked) AND attempts=%s AND status='running' AND deadline>clock_timestamp()
        """,
            (
                run["id"],
                Jsonb(run["state"]),
                status,
                error,
                delay,
                status,
                run["attempts"],
            ),
        ).rowcount
