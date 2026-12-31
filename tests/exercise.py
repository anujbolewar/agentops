"""Run against a dedicated Compose project. The recovery case kills one worker."""

import math
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

client = httpx.Client(
    base_url="http://127.0.0.1:8181",
    headers={
        "X-API-Key": Path(".api.env").read_text().splitlines()[0].split("=", 1)[1]
    },
    trust_env=False,
)


def submit(prompt, key=None):
    return client.post(
        "/runs",
        json={"prompt": prompt},
        headers={"Idempotency-Key": key or str(uuid.uuid4())},
    )


def wait(job, checkpoint=False):
    for _ in range(800):
        row = client.get("/runs/" + job).raise_for_status().json()
        assert row["status"] != "failed", row
        if checkpoint and row["state"].get("category") and row["status"] == "running":
            return row
        if row["status"] == "succeeded":
            assert not checkpoint, "Start workers with STEP_DELAY=2"
            return row
        time.sleep(0.05)
    raise TimeoutError(job)


def recover():
    prompt = "queue " + uuid.uuid4().hex
    key = uuid.uuid4().hex
    assert (
        client.post(
            "/runs", json={"prompt": prompt}, headers={"X-API-Key": "wrong"}
        ).status_code
        == 401
    )
    job = submit(prompt, key).raise_for_status().json()["id"]
    assert submit(prompt, key).json()["id"] == job
    assert submit("other", key).status_code == 409
    row = wait(job, True)
    cid = row["owner"].split("-")[0]
    ids = subprocess.check_output(
        ["docker", "compose", "ps", "-q", "worker"], text=True
    ).splitlines()
    assert any(i.startswith(cid) for i in ids)
    start = time.monotonic()
    subprocess.run(["docker", "kill", cid], check=True)
    try:
        result = wait(job)
        assert result["attempts"] == 2 and result["owner"] != row["owner"], result
        assert result["state"]["category"] == "queue"
        print("Recovered on attempt 2 in %.2fs" % (time.monotonic() - start))
        time.sleep(0.15)
        assert submit(prompt).json()["cached"]
    finally:
        subprocess.run(["docker", "start", cid], check=True)


def bench(n, c):
    def single(i):
        start = time.monotonic()
        job = submit("timeout " + uuid.uuid4().hex).raise_for_status().json()
        assert not job["cached"]
        assert wait(job["id"])["state"]["category"] == "timeout"
        return time.monotonic() - start

    start = time.monotonic()
    with ThreadPoolExecutor(c) as pool:
        times = sorted(pool.map(single, range(n)))
    print(f"{n} runs, concurrency {c}, {n / (time.monotonic() - start):.2f} runs/s")
    for p in [50, 95, 99]:
        print(f"p{p} {times[math.ceil(n * p / 100) - 1] * 1000:.1f} ms")


if __name__ == "__main__":
    if sys.argv[1] == "recover":
        recover()
    else:
        bench(int(sys.argv[1]), int(sys.argv[2]))
