import { randomUUID } from "node:crypto";
import { strict as assert } from "node:assert";

try {
  const { redis, submissionLimiter } = await import("../lib/redis.ts");
  assert.equal(await redis.ping(), "PONG");
  const id = "check:" + randomUUID();
  const key = "agentops:" + id;
  assert.equal(await redis.set(key, id, { ex: 60, nx: true }), "OK");
  try {
    assert.equal(await redis.get(key), id);
    const limiter = submissionLimiter(redis, 1);
    const first = await limiter.limit(id);
    const second = await limiter.limit(id);
    await Promise.all([first.pending, second.pending]);
    assert.ok(first.success);
    if (first.reset === second.reset) assert.ok(!second.success);
    else assert.ok(!(await limiter.limit(id)).success);
    console.log("Redis ping, expiring write, read and quota checks passed.");
  } finally {
    await redis.del(key);
  }
} catch {
  console.error(
    "Redis check failed. Verify REST credentials, permissions and connectivity.",
  );
  process.exitCode = 1;
}
