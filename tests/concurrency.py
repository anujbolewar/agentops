"""Public telemetry and idempotency contract checks against a running service."""

import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
from exercise import client, submit

base = str(client.base_url).rstrip("/") + "/"
assert httpx.get(base + "runs").status_code in (401, 403)
assert client.get("/runs?limit=101").status_code == 422
key = uuid.uuid4().hex
incident = (
    "Queue depth continues to grow while workers are healthy. What should I inspect? "
    + key
)
with ThreadPoolExecutor(12) as executor:
    rows = list(
        executor.map(
            lambda _: submit(incident, key).raise_for_status().json(), range(12)
        )
    )
assert len({r["id"] for r in rows}) == 1
assert submit("conflicting incident", key).status_code == 409
for window in [1, 24, 168]:
    result = httpx.get(base + "summary", params={"hours": window}).raise_for_status()
    assert key not in result.text
    data = result.json()
    assert len(data["buckets"]) == 24
    assert sum(b["submitted"] for b in data["buckets"]) == data["stats"]["total"]
print("Concurrent idempotency, access control and aggregate counts passed")
