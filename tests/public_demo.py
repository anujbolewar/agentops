"""Exercise the public boundary in an isolated version with no worker."""

import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

import api
import demo
import runtime as rt

rt.version = "demo-test-" + uuid.uuid4().hex
rt.model = "test-model"
with TestClient(api.app) as client:
    try:
        with ThreadPoolExecutor(8) as pool:
            jobs = list(
                pool.map(
                    lambda _: (
                        client.post("/demo/runs", json={"prompt": "override"})
                        .raise_for_status()
                        .json()
                    ),
                    range(8),
                )
            )
        assert sum(not job["shared"] for job in jobs) == 1
        assert len({job["id"] for job in jobs}) == 1
        url = "/demo/runs/" + jobs[0]["id"]
        assert client.get(url).json()["status"] == "queued"
        with rt.pool.connection() as db:
            assert (
                db.execute(
                    "SELECT prompt FROM runs WHERE version=%s", (rt.version,)
                ).fetchone()["prompt"]
                == demo.PROMPT
            )
            private = db.execute(
                "INSERT INTO runs(prompt,version) VALUES (%s,%s) RETURNING id",
                (demo.PROMPT, rt.version),
            ).fetchone()["id"]
        assert client.get("/demo/runs/" + str(private)).status_code == 404
        assert client.get("/runs").status_code in (401, 403)
        assert (
            client.post(
                "/runs",
                json={"prompt": "test"},
                headers={
                    "X-API-Key": api.token,
                    "Idempotency-Key": demo.PREFIX + "fake",
                },
            ).status_code
            == 422
        )
        assert (
            client.get(url, headers={"Origin": demo.ORIGIN}).headers[
                "access-control-allow-origin"
            ]
            == demo.ORIGIN
        )
        rt.model = "rules"
        assert client.post("/demo/runs").status_code == 503
        print(
            "Public run deduplication, fixed input, isolation and demo fallback passed"
        )
    finally:
        with rt.pool.connection() as db:
            db.execute("DELETE FROM runs WHERE version=%s", (rt.version,))
