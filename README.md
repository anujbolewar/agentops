# AgentOps

A distributed runtime for a LangGraph incident-triage agent. Submit an incident, kill the worker mid-run, and watch another worker finish from the last saved step. The default graph uses a local playbook. An optional chat model can write the diagnostic advice.

**Measured locally** · 100 uncached runs at concurrency 10 · 59.87 runs/s on a warm pass · 261.5 ms p95 · 5.93 s to recover a deliberately interrupted run. [Test conditions and limitations](#measurements)

```mermaid
flowchart LR
  C[Client] --> A[FastAPI]
  A --> R[(Redis quota and cache)]
  A --> P[(PostgreSQL queue and checkpoints)]
  W1[LangGraph worker A] <--> P
  W2[LangGraph worker B] <--> P
  W1 --> R
  W2 --> R
  G[Grafana] --> M[Prometheus] --> A
```

## Run locally

Requires Docker Compose v2 and OpenSSL. The first command generates random local credentials. Keep both env files private.

```bash
sh setup.sh
docker compose up -d --build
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

[API docs](http://127.0.0.1:8181/docs) · [Grafana dashboard](http://127.0.0.1:3000/d/agentops) · [Prometheus](http://127.0.0.1:9090). Grafana uses admin and GRAFANA_PASSWORD from .env. Run `docker compose down` to stop while keeping the PostgreSQL volume.

### Model mode

Set MODEL to a model ID, MODEL_URL to a trusted full OpenAI-compatible chat completions endpoint and MODEL_KEY to its credential in .env. Recreate API and workers together. Model mode sends prompts to the configured provider and can incur charges. The default MODEL=rules is deterministic and offline. Drain old jobs before changing model configuration because workers claim only matching versions.

### Delivery guarantees

- A unique idempotency key identifies a submission. Reusing it with different input returns 409. A separate five-minute cache can answer a new submission with an identical prompt and model configuration.
- Redis enforces a shared fixed window of 600 submissions per minute by default. Set RPM in .api.env to override. Redis outages reject submissions with 503. Already claimed tasks can still commit results.
- Each worker claims one due row with `FOR UPDATE SKIP LOCKED`. Faster workers naturally claim more work. PostgreSQL commits the lease before graph execution, so model latency does not hold row locks.
- Heartbeats renew a 15-second lease. Every checkpoint checks the attempt number and lease deadline. Recovery uses the saved category to skip classification. The advice and terminal status commit together.
- Execution is **at least once**. A model request may repeat after a crash. Use idempotent external tools. Exceptions retry after 2 and 4 seconds. Three unsuccessful executions exhaust the budget. A fourth claim after three crashes only marks the run failed.
- The example supports one tenant and one graph. Before public exposure, add TLS, tenant isolation, data retention and private metrics access. Metrics scan historical rows, so large deployments need rollups. PostgreSQL and Redis are single instances in Compose.

## Reproduce the failure test

Use an isolated Compose project. This test issues docker kill against one of its workers. Install Python 3.12 and httpx on the host. Run from the repository root.

```bash
sh setup.sh
STEP_DELAY=2 LEASE_SECONDS=4 docker compose up -d --build api worker
until curl -fsS http://127.0.0.1:8181/ready; do sleep 1; done
python tests/exercise.py recover
docker compose exec -T api python - < tests/fencing.py
docker compose exec -T api python - < tests/model.py
docker compose exec -T api python - < tests/quota.py
docker compose up -d api worker
until curl -fsS http://127.0.0.1:8181/ready; do sleep 1; done
python tests/exercise.py 100 10
```

## Measurements

Two local Python workers and one Uvicorn process on a shared Cloud machine, with PostgreSQL 16 and Redis 7 in Docker. Each pass used 100 unique prompts, ten client threads, no artificial delay and no model network traffic. Timings include submission, scheduling and polling every 50 ms.

| Pass | Completed | Runs/s | p50 | p95 | p99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| After startup | 100/100 | 39.23 | 218.6 ms | 451.5 ms | 556.9 ms |
| Warm | 100/100 | 59.87 | 149.6 ms | 261.5 ms | 293.9 ms |

A separate Docker test killed the owner after classification. With a four-second lease and two-second artificial advice delay, a different worker completed attempt two in 5.93 seconds from kill to client observation. Tests also exercised authentication, conflicting keys, cache reuse, quota rejection, expired writes, retry exhaustion and a mocked model response. These short tests measure runtime overhead. Sustained capacity and live inference latency remain unmeasured.

## Kubernetes

[Manifests](deploy/kubernetes.yaml) target a cluster with Metrics Server, KEDA, PostgreSQL and Redis. Build the image and load it into the cluster as agentops:local or replace both image references with the same immutable registry tag. Supply DATABASE_URL and REDIS_URL through a local runtime.env outside the repository. Include optional model settings there. Use a PostgreSQL connection string compatible with KEDA and psycopg.

```bash
kubectl create secret generic agentops-runtime --from-env-file=../runtime.env
kubectl create secret generic agentops-auth --from-env-file=.api.env
kubectl apply -f deploy/kubernetes.yaml
kubectl get deployments,hpa,scaledobjects
kubectl port-forward service/agentops 8181:80
```

A ClusterIP service balances API connections across 2–6 pods scaled at 65% CPU. KEDA targets five outstanding runs per worker, bounded at 2–12 workers. Allow sufficient database connections for all replicas. Kubernetes 1.32 and KEDA 2.17.2 schemas were checked offline. Live cluster scaling remains untested.

[Design references and delivery plan](PLAN.md)
