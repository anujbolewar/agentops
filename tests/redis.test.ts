import assert from "node:assert/strict";
import { test } from "node:test";

const url = "https://test-client.upstash.io";
const token = "test-only";
process.env.UPSTASH_REDIS_REST_URL = url;
process.env.UPSTASH_REDIS_REST_TOKEN = token;
const { createRedis, redis, submissionLimiter } = await import(
  "../lib/redis.ts"
);

test("rejects missing secrets and unsafe endpoints before making requests", () => {
  assert.throws(() => createRedis({}), /UPSTASH_REDIS_REST_TOKEN/);
  for (const endpoint of [
    "http://test.upstash.io",
    url + ".example.org",
    url + "/x",
  ]) {
    assert.throws(
      () =>
        createRedis({
          UPSTASH_REDIS_REST_URL: endpoint,
          UPSTASH_REDIS_REST_TOKEN: token,
        }),
      /HTTPS/,
    );
  }
});

test("isolates the TS quota and rejects requests over the configured limit", async (t) => {
  assert.throws(() => submissionLimiter(redis, 0), RangeError);
  let count = 0;
  t.mock.method(
    globalThis,
    "fetch",
    async (endpoint: string, init: RequestInit) => {
      assert.equal(endpoint, url + "/pipeline");
      const [[command, , , key]] = JSON.parse(String(init.body));
      assert.equal(command, "evalsha");
      assert.match(key, /^agentops:ts:submissions:tenant:/);
      return Response.json([{ result: [++count, 1] }]);
    },
  );
  const limiter = submissionLimiter(redis, 1);
  assert.equal((await limiter.limit("tenant")).success, true);
  assert.equal((await limiter.limit("tenant")).success, false);
});

test("network outages never grant capacity or replay the increment", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", async () => {
    throw new Error("offline");
  });
  await assert.rejects(submissionLimiter(redis, 1).limit("outage"), /offline/);
  assert.equal(fetch.mock.callCount(), 1);
});
