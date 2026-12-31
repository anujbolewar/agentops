# AgentOps

**[Try the interactive demo on Netlify](https://agentops-anuj.netlify.app/)** · [Live dashboard](https://api-production-db4f1e91.up.railway.app/) · [API docs](https://api-production-db4f1e91.up.railway.app/docs) · [CI results](https://github.com/anujbolewar/agentops/actions/workflows/verify.yml)

AgentOps saves progress while an AI agent investigates an incident. If a worker crashes, another can resume the job from its last checkpoint.

### A one-minute tour

1. Select **Run live example** to see how the agent investigates a checkout timeout. No sign-in is required. Visitors share one result per UTC hour per model configuration.
2. Select **Watch recovery** to see a worker fail and a replacement finish the job. The replay uses a measured test outcome with illustrative timing. It starts automatically if the live request fails.
3. Open the dashboard to see worker health, latency and throughput. Private history and custom prompts require an API key.

**Presentation backups** · [Independent walkthrough](https://agentops-by-anuj.sincerefern65.chatgpt.site/) · [Railway demo](https://api-production-db4f1e91.up.railway.app/demo) · [Offline HTML](https://github.com/anujbolewar/agentops/raw/refs/heads/main/web/demo.html) (save and open locally)

**Recovery with real inference** · A worker was killed after classification. Its replacement resumed the checkpoint and returned Qwen advice on attempt two. The isolated test took 11.52 seconds including startup. [Test conditions](#measurements)

![Execution console showing measured model runs](docs/overview.png)

```mermaid
flowchart LR
  C[Client] --> A[FastAPI]
  A --> R[(Redis quota and cache)]
  A --> P[(PostgreSQL queue and checkpoints)]
  W1[LangGraph worker A] <--> P
  W2[LangGraph worker B] <--> P
  W1 --> R
  W2 --> R
  W1 & W2 --> L[Inference server]
  G[Grafana] --> M[Prometheus] --> A
```

## Hosted demo

Netlify serves the interactive walkthrough. Its two [proxy rules](deploy/netlify/_redirects) forward the fixed public example and its status to FastAPI on Railway. The API and worker use Neon PostgreSQL, Upstash Redis and Groq inference. No production credentials belong in the static build.

To rebuild the public site, run `sh scripts/build-demo.sh` in a clean checkout. [netlify.toml](netlify.toml) publishes only `dist/`. The current deployment was published manually. Future repository pushes require a new Netlify deploy unless continuous deployment is enabled.

## Where each technology fits

| Technology | What it does | Where to look |
| --- | --- | --- |
| FastAPI | Accepts jobs, returns status and exposes metrics on Railway. The public example has its own restricted routes. | [API](api.py) · [Public demo](demo.py) |
| LangGraph | The Railway worker classifies the incident and generates advice. A saved category lets a replacement worker skip classification. | [Graph](worker.py#L85-L93) · [Execution](worker.py#L121-L135) |
| PostgreSQL (Neon) | Holds the durable queue, worker leases and checkpoints. Workers use `FOR UPDATE SKIP LOCKED` to claim different jobs concurrently. | [Storage and job claims](runtime.py) |
| Redis (Upstash) | Enforces the authenticated submission quota and caches successful results for five minutes. The public demo shares results separately by hour. | [Quota and lookup](api.py#L67-L84) · [Cache write](worker.py#L129-L135) |
| Docker | Packages the Python application. Compose starts the API, workers, databases and monitoring locally. | [Image](Dockerfile) · [Services](compose.yaml) |
| Kubernetes | Defines API load balancing, CPU autoscaling and queue-based worker scaling for a separate cluster. The public deployment runs on Railway. | [Cluster manifest](deploy/kubernetes.yaml) |
| Grafana | The local dashboard reads Prometheus metrics for worker health, retries, cache hits, p95 duration and run states. | [Dashboard](monitoring/boards/runtime.json) · [Scrape config](monitoring/prometheus.yml) |

## Run locally

Use Docker Compose 2.24 or later, curl, OpenSSL and sha256sum. Allow several GB of free disk and memory. The launcher generates local credentials, downloads the [Qwen GGUF](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) model (1.12 GB), verifies its SHA-256 and starts the stack. No provider account is required.

Open the [execution console](http://127.0.0.1:8181) after startup. Select **Connect** and use API_KEY from .api.env. The key stays in browser memory. The console shows the current model configuration’s runs, with worker count across the deployment. Public aggregate routes expose no prompts. Protect the entire application with network access controls. Keep all env files private.

```bash
sh start.sh
curl -fsS http://127.0.0.1:8181/ready
. ./.api.env
curl -sS http://127.0.0.1:8181/runs \
  -H "X-API-Key: $API_KEY" -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: incident-001' \
  -d '{"prompt":"Queue depth doubled just after rollout"}'
```

Copy the returned ID into the following request. Poll until the status is `succeeded` or `failed`.

```bash
curl -sS -H "X-API-Key: $API_KEY" http://127.0.0.1:8181/runs/REPLACE_WITH_ID
```

[API docs](http://127.0.0.1:8181/docs) · [Grafana dashboard](http://127.0.0.1:3000/d/agentops) · [Prometheus](http://127.0.0.1:9090). Grafana uses admin and GRAFANA_PASSWORD from .env. Run `docker compose --profile local down` to stop while keeping the PostgreSQL volume.

### Choosing an engine

- **Local model** — `sh start.sh`. No external inference requests. Check the upstream model terms before redistribution. Weights stay out of Git.
- **Remote model** — export MODEL and MODEL_URL (a full HTTPS chat completions URL), place MODEL_KEY in .model.env and run `sh start.sh remote`. Only the worker needs that file. Prompts leave the machine in this mode. Provider charges may apply.
- **Demo fallback** — `sh start.sh demo`. Uses rules without a model. Model outages produce visible failures after bounded retries. There is no silent switch to rules.

Drain pending jobs before changing engine or endpoint. Workers only claim matching graph versions. Use the launcher to re-create services with the intended settings. Keep the model endpoint free of credentials because it forms part of the version stored in PostgreSQL.

### Delivery guarantees

- A unique idempotency key identifies a submission. Reusing it with different input returns 409. A separate five-minute cache can answer a new submission with an identical prompt and model configuration.
- Redis enforces a shared fixed window of 600 submissions per minute by default. Set RPM in .api.env to override. Redis outages reject submissions with 503. Already claimed tasks can still commit results.
- Each worker claims one due row with `FOR UPDATE SKIP LOCKED`. Faster workers naturally claim more work. PostgreSQL commits the lease before graph execution, so model latency does not hold row locks.
- Heartbeats renew a 15-second lease. Every checkpoint checks the attempt number and lease deadline. Recovery uses the saved category to skip classification. The advice and terminal status commit together.
- Execution is **at least once**. A model request may repeat after a crash. Use idempotent external tools. Exceptions retry after 2 and 4 seconds. Three unsuccessful executions exhaust the budget. A fourth claim after three crashes only marks the run failed. A supervisor exits on a stuck graph after RUN_TIMEOUT_SECONDS (default 90). The container restart policy replaces the process. SIGTERM stops new claims while the active attempt drains.
- The example supports one tenant and one graph. Before public exposure, add TLS, tenant isolation, data retention and private metrics access. Metrics scan historical rows, so large deployments need rollups. PostgreSQL and Redis are single instances in Compose.

## Reproduce the tests

Run these commands in a disposable checkout on a dedicated Compose project. The test script uses demo mode and intentionally kills one worker. It tests lease expiry under a database lock, deadlines, retry exhaustion, quota rejection, simultaneous duplicate submissions and browser interaction at two widths.

```bash
python -m pip install httpx playwright
python -m playwright install chromium
sh verify.sh
MODEL=rules docker compose up -d api worker
python tests/exercise.py 100 10
```

For real inference, start the local model instead and run `python tests/browser.py` against that stack. Use an empty database or a fresh prompt to exclude cache hits. Changes to credentials, model or URL must be applied consistently to both API and workers.

## Measurements

The live 0.2 test used Qwen2.5 1.5B Q4_K_M on two shared CPU cores. One checkout incident took about 18 seconds. A separate worker-loss test used a four-second lease, started a new worker and verified ownership changed before returning generated advice. The sample is too small to estimate tail latency. The Cloud test ran native Python and llama.cpp b5120 with PostgreSQL and Redis in Docker. The pinned Compose inference image is a separate distribution.

### Earlier rules-only baseline (0.1)

Two local Python workers and one Uvicorn process on a shared Cloud machine, with PostgreSQL 16 and Redis 7 in Docker. Each pass used 100 unique prompts, ten client threads, no artificial delay and no model network traffic. Timings include submission, scheduling and polling every 50 ms.

| Pass | Completed | Runs/s | p50 | p95 | p99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| After startup | 100/100 | 39.23 | 218.6 ms | 451.5 ms | 556.9 ms |
| Warm | 100/100 | 59.87 | 149.6 ms | 261.5 ms | 293.9 ms |

A separate Docker test killed the owner after classification. With a four-second lease and two-second artificial advice delay, a different worker completed attempt two in 5.93 seconds from kill to client observation. Tests also exercised authentication, conflicting keys, cache reuse, quota rejection, expired writes, retry exhaustion and a mocked model response. These short tests measure runtime overhead. Sustained capacity remains unmeasured.

## Kubernetes

[Manifests](deploy/kubernetes.yaml) target a cluster with Metrics Server, KEDA, PostgreSQL and Redis. Build the image and load it into the cluster as agentops:local or replace both image references with the same immutable registry tag. Supply DATABASE_URL, REDIS_URL, MODEL and MODEL_URL through a local runtime.env outside the repository. Point MODEL_URL to a reachable inference service. The manifests do not deploy inference. If needed, inject MODEL_KEY only into the worker through a dedicated Secret. Use a PostgreSQL connection string compatible with KEDA and psycopg.

```bash
kubectl create secret generic agentops-runtime --from-env-file=../runtime.env
kubectl create secret generic agentops-auth --from-env-file=.api.env
kubectl apply -f deploy/kubernetes.yaml
kubectl get deployments,hpa,scaledobjects
kubectl port-forward service/agentops 8181:80
```

A ClusterIP service balances API connections across 2–6 pods scaled at 65% CPU. KEDA targets five outstanding runs per worker, bounded at 2–12 workers. Allow sufficient database connections for all replicas. Kubernetes 1.32 and KEDA 2.17.2 schemas were checked offline. Live cluster scaling remains untested.

[Design references and delivery plan](PLAN.md)

## Upstash Redis for server-side TypeScript

[lib/redis.ts](lib/redis.ts) exports a Redis REST client and a fixed-window submission limiter. Supply UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN in the untracked .env file or a server-side secret manager. Never expose these to web/app.js. The FastAPI service and Python workers continue to use REDIS_URL through the Redis protocol. REST credentials are separate.

With Node 24.5 or later, run `npm ci`, then `npm run typecheck` and `npm run test:redis` for offline checks. Run `npm run check:redis` to test live access with an isolated, expiring key and a one-request quota.

For a TypeScript server, call `await ratelimit.limit(identifier)` with an opaque, trusted identifier. The default is 600 requests per minute per identifier, configurable with RPM. Return HTTP 429 when success is false and HTTP 503 on a Redis error. This limiter has its own key prefix and does not share counts with the Python API.
