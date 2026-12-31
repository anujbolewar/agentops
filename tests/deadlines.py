"""Regression checks for row lock waiting and unresponsive graph code."""

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import runtime as rt
import worker

rt.start()
rt.version = "deadline-" + uuid.uuid4().hex
with rt.pool.connection() as db:
    job = db.execute(
        """INSERT INTO runs(prompt,version,status,attempts,deadline)
           VALUES ('test',%s,'running',1,clock_timestamp()+interval '1 second')
           RETURNING *""",
        (rt.version,),
    ).fetchone()

try:
    with ThreadPoolExecutor(1) as executor:
        with rt.pool.connection() as db:
            db.execute("SELECT id FROM runs WHERE id=%s FOR UPDATE", (job["id"],))
            write = executor.submit(rt.update, job, "succeeded")
            time.sleep(0.25)
            assert not write.done()
            time.sleep(1)
        assert write.result(timeout=2) == 0
    hang = threading.Event()
    with (
        patch.object(worker, "execute", lambda _: hang.wait(5)),
        patch.object(rt, "run_timeout", 1),
    ):
        try:
            worker.supervise("deadline-test", job)
        except SystemExit as exc:
            assert exc.code == 124
        else:
            raise AssertionError("Stuck attempt did not stop worker")
        finally:
            hang.set()
    print("Blocked write rejected and stalled graph stopped")
finally:
    with rt.pool.connection() as db:
        db.execute("DELETE FROM runs WHERE id=%s", (job["id"],))
