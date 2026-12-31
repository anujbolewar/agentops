import json
import os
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


playbook = {
    "memory": "Inspect container RSS and OOMKilled events before changing limits.",
    "timeout": "Compare upstream p95 latency with connection pool wait time.",
    "queue": "Check worker heartbeats and the age of the oldest queued run.",
    "general": "Correlate the first error with recent deploys and dependency health.",
}


def classify(state):
    text = state["prompt"].lower()
    category = next((k for k in playbook if k in text), "general")
    return {"category": category}


def advise(state):
    time.sleep(float(os.getenv("STEP_DELAY", "0")))
    hint = playbook[state["category"]]
    if rt.model == "rules":
        return {"advice": hint}
    response = httpx.post(
        os.environ["MODEL_URL"],
        timeout=45,
        headers={"Authorization": "Bearer " + os.getenv("MODEL_KEY", "")},
        json={
            "model": rt.model,
            "max_tokens": 300,
            "messages": [
                {
                    "role": "system",
                    "content": "Triage this incident. Suggest safe diagnostics. "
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
    return {"advice": answer}


builder = StateGraph(State)
builder.add_node("classify", classify)
builder.add_node("advise", advise)
builder.add_conditional_edges(
    START, lambda s: "advise" if "category" in s else "classify"
)
builder.add_edge("classify", "advise")
builder.add_edge("advise", END)
graph = builder.compile()


def heartbeat(name, run, stop):
    while not stop.is_set():
        with rt.pool.connection() as db:
            db.execute(
                """INSERT INTO workers VALUES (%s,now())
               ON CONFLICT(name) DO UPDATE SET seen=now()""",
                (name,),
            )
            if run:
                db.execute(
                    """UPDATE runs SET deadline=now()+%s*interval '1 second'
                  WHERE id=%s AND status='running' AND attempts=%s AND deadline>now()""",
                    (rt.lease, run["id"], run["attempts"]),
                )
        stop.wait(rt.lease / 3)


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


if __name__ == "__main__":
    rt.start()
    name = socket.gethostname() + "-" + uuid.uuid4().hex[:8]
    threading.Thread(
        target=heartbeat, args=(name, None, threading.Event()), daemon=True
    ).start()
    while True:
        run = rt.claim(name)
        if not run:
            time.sleep(0.1)
            continue
        stop = threading.Event()
        thread = threading.Thread(target=heartbeat, args=(name, run, stop))
        thread.start()
        try:
            execute(run)
        finally:
            stop.set()
            thread.join()
