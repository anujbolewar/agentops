"""Exercise real Redis Lua quota logic on an isolated key."""

import uuid
from unittest.mock import patch

from fastapi import HTTPException

import api

key = uuid.uuid4().hex
evaluate = api.rt.cache.eval


def isolated(script, count, unused):
    return evaluate(script, count, key)


with patch.object(api.rt.cache, "eval", isolated), patch.dict(api.os.environ, RPM="1"):
    assert evaluate("return redis.call('SET',KEYS[1],1,'EX',60)", 1, key)
    try:
        api.submit(api.Task(prompt="quota"), None)
    except HTTPException as exc:
        assert exc.status_code == 429
        print("Quota rejection passed")
    else:
        raise AssertionError("Expected HTTP 429")
