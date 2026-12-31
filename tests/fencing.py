"""Pipe into python inside an API container on an isolated test deployment."""

import uuid
from unittest.mock import patch

import runtime as rt
import worker

rt.version = "test-" + uuid.uuid4().hex
rt.start()
with rt.pool.connection() as db:
    job = db.execute(
        "INSERT INTO runs(prompt,version) VALUES ('timeout',%s) RETURNING id",
        (rt.version,),
    ).fetchone()["id"]


def expire():
    with rt.pool.connection() as db:
        db.execute("UPDATE runs SET deadline=now() WHERE id=%s", (job,))


try:
    old = rt.claim("old")
    assert rt.claim("other") is None
    expire()
    new = rt.claim("new")
    assert not rt.update(old, "succeeded")
    with patch.object(worker.graph, "stream", side_effect=TimeoutError):
        worker.execute(new)
        assert rt.claim("early") is None
        expire()
        worker.execute(rt.claim("last"))
    with rt.pool.connection() as db:
        row = db.execute(
            "SELECT status,attempts,error FROM runs WHERE id=%s", (job,)
        ).fetchone()
        assert row == {"status": "failed", "attempts": 3, "error": "TimeoutError"}, row
    print("Lease fencing, retry backoff and terminal failure passed")
finally:
    with rt.pool.connection() as db:
        db.execute("DELETE FROM runs WHERE id=%s AND version=%s", (job, rt.version))
