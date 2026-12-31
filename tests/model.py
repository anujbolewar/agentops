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

    with patch.object(worker.rt, "model", "openai/gpt-oss-20b"):
        worker.advise({"category": "memory", "prompt": "High RSS"})
        params = post.call_args.kwargs["json"]
        assert params["reasoning_effort"] == "low"
        assert "max_tokens" not in params and params["max_completion_tokens"] >= 512

    for code, attempt, expected in [
        (401, 1, "failed"),
        (404, 1, "failed"),
        (429, 1, "queued"),
        (503, 3, "failed"),
    ]:
        post.return_value = httpx.Response(
            code,
            request=httpx.Request("POST", "https://example.invalid"),
            text="private",
        )
        run = {"prompt": "queue", "state": {"category": "queue"}, "attempts": attempt}
        with patch.object(worker.rt, "update") as update:
            worker.execute(run)
            update.assert_called_once_with(run, expected, f"ModelHTTP{code}")
    print("Reasoning budget, retry policy and safe error reporting passed")
