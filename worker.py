import json
import logging
import os
import signal
import socket
import threading
import time
import uuid
from typing import TypedDict

import httpx
from langgraph.graph import END, START, StateGraph
from redis.exceptions import RedisError

import runtime as rt


class State(TypedDict, total=False):
    prompt: str
    category: str
    advice: str
    engine: str


playbook = {
    "memory": "Inspect container RSS and OOMKilled events before changing limits.",
    "timeout": "Compare upstream p95 latency with connection pool wait time.",
    "queue": "Check worker heartbeats and the age of the oldest queued run.",
    "general": "Correlate the first error with recent deploys and dependency health.",
}


def classify(state):
    text = (
        state["prompt"]
        .lower()
        .replace("time out", "timeout")
        .replace("timed out", "timeout")
        .replace("oomkilled", "memory")
    )
    category = next((k for k in playbook if k in text), "general")
    return {"category": category}


def advise(state):
    time.sleep(float(os.getenv("STEP_DELAY", "0")))
    hint = playbook[state["category"]]
    if rt.model == "rules":
        return {"advice": hint, "engine": "rules"}
    response = httpx.post(
        os.environ["MODEL_URL"],
        timeout=45,
        headers={"Authorization": "Bearer " + os.environ["MODEL_KEY"]}
        if os.getenv("MODEL_KEY")
        else {},
        json={
            "model": rt.model,
            "max_tokens": 160,
            "temperature": 0.1,
            "messages": [
                {
                    "role": "system",
                    "content": "Use plain text. Give two read-only checks in under 70 words total. Do not claim you performed them. Consider this hint: "
                    + hint,
                },
                {"role": "user", "content": state["prompt"]},
            ],
        },
    )
    response.raise_for_status()
    answer = response.json()["choices"][0]["message"]["content"]
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("Empty answer")
    return {"advice": answer.strip(), "engine": rt.model}


builder = StateGraph(State)
builder.add_node("classify", classify)
builder.add_node("advise", advise)
builder.add_conditional_edges(
    START, lambda s: "advise" if "category" in s else "classify"
)
builder.add_edge("classify", "advise")
builder.add_edge("advise", END)
graph = builder.compile()


def heartbeat(name, run=None):
    """Publish worker liveness and renew only a lease we still own."""
    with rt.pool.connection() as db:
        db.execute(
            """INSERT INTO workers VALUES (%s,clock_timestamp())
               ON CONFLICT(name) DO UPDATE SET seen=excluded.seen""",
            (name,),
        )
        if run is not None:
            db.execute(
                """WITH locked AS MATERIALIZED (
                     SELECT id FROM runs WHERE id=%s FOR UPDATE
                   )
                   UPDATE runs SET deadline=clock_timestamp()+%s*interval '1 second'
                   WHERE id=(SELECT id FROM locked) AND status='running'
                     AND attempts=%s AND deadline>clock_timestamp()""",
                (run["id"], rt.lease, run["attempts"]),
            )


def execute(run):
    if run["attempts"] > 3:
        rt.update(run, "failed", "LeaseExpired")
        return
    try:
        for event in graph.stream(
            {"prompt": run["prompt"], **run["state"]}, stream_mode="updates"
        ):
            for node, patch in event.items():
                run["state"].update(patch)
                done = node == "advise"
                if not rt.update(run, "succeeded" if done else "running"):
                    return
                if done:
                    try:
                        rt.cache.setex(
                            rt.cache_key(run["prompt"]), 300, json.dumps(run["state"])
                        )
                    except RedisError:
                        pass
    except Exception as exc:  # noqa: BLE001 - isolate failures of arbitrary graph nodes
        rt.update(
            run, "failed" if run["attempts"] >= 3 else "queued", type(exc).__name__
        )


def supervise(name, run):
    """One bounded attempt. Process exit lets the orchestrator replace hung code."""
    finished = threading.Event()

    def attempt():
        try:
            execute(run)
        finally:
            finished.set()

    deadline = time.monotonic() + rt.run_timeout
    threading.Thread(target=attempt, daemon=True).start()
    while not finished.wait(min(rt.lease / 3, max(0, deadline - time.monotonic()))):
        if time.monotonic() >= deadline:
            logging.getLogger(__name__).error(
                "Execution deadline exceeded for run %s", run["id"]
            )
            raise SystemExit(124)
        heartbeat(name, run)


def main():
    draining = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: draining.set())
    rt.start()
    name = socket.gethostname() + "-" + uuid.uuid4().hex[:8]
    next_beat = 0
    try:
        while not draining.is_set():
            if time.monotonic() >= next_beat:
                heartbeat(name)
                next_beat = time.monotonic() + rt.lease / 3
            run = rt.claim(name)
            if run is None:
                draining.wait(0.1)
            else:
                supervise(name, run)
    finally:
        rt.pool.close()


if __name__ == "__main__":
    main()
