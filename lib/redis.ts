import { Redis } from "@upstash/redis";
import { Ratelimit } from "@upstash/ratelimit";

// Server only. Never put either REST credential into the browser bundle.
export function createRedis(env: NodeJS.ProcessEnv): Redis {
  const url = env.UPSTASH_REDIS_REST_URL?.trim();
  const token = env.UPSTASH_REDIS_REST_TOKEN?.trim();
  if (!url || !token) {
    throw new Error("Set UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN");
  }
  if (!/^https:\/\/[a-z0-9-]+\.upstash\.io\/?$/i.test(url)) {
    throw new Error("Expected an HTTPS Upstash Redis REST endpoint");
  }
  return new Redis({
    url,
    token,
    retry: false, // Replaying an ambiguous increment can double-charge the quota.
    signal: () => AbortSignal.timeout(3000),
  });
}

export const redis = createRedis(process.env);

export function submissionLimiter(client: Redis, rpm: number) {
  if (!Number.isSafeInteger(rpm) || rpm <= 0) {
    throw new RangeError("RPM must be a positive integer");
  }
  return new Ratelimit({
    redis: client,
    prefix: "agentops:ts:submissions",
    limiter: Ratelimit.fixedWindow(rpm, "1 m"),
    // Use the HTTP deadline above. The SDK's default timeout permits requests.
    timeout: 0,
    analytics: false,
  });
}

export const ratelimit = submissionLimiter(
  redis,
  Number(process.env.RPM ?? 600),
);
