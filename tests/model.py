"""Offline model adapter and checkpoint replay check."""

from unittest.mock import patch

import httpx

import worker

with (
    patch.object(worker.rt, "model", "test"),
    patch.dict(worker.os.environ, MODEL_URL="https://example.invalid/completions"),
    patch.object(worker.httpx, "post") as post,
):
    post.return_value = httpx.Response(
        200,
        request=httpx.Request("POST", "https://example.invalid"),
        json={"choices": [{"message": {"content": "Inspect queue lag"}}]},
    )
    result = worker.graph.invoke({"prompt": "timeout", "category": "queue"})
    assert result["category"] == "queue" and result["advice"] == "Inspect queue lag"
    assert post.call_count == 1
    print("Resumed from saved category and parsed model response")
