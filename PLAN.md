# AgentOps delivery plan

1. Compare [LangGraph](https://github.com/langchain-ai/langgraph) for execution graphs, [Celery](https://github.com/celery/celery) for competing consumers and [Temporal](https://github.com/temporalio/temporal) for durable execution. Build a small original runtime with LangGraph as a dependency.
2. Submit idempotent runs through FastAPI. Keep the queue, lease and last completed graph node in one PostgreSQL row. Use Redis for shared quotas and short-lived result reuse.
3. Exercise two workers, kill one after a checkpoint and verify the surviving worker resumes it. Check stale writes, retries and terminal errors.
4. Measure end-to-end throughput and tail latency. Provision Grafana and Prometheus. Provide Kubernetes deployments and autoscaling.
5. Publish to GitHub and run a free Docker Compose deployment. Keep model calls optional to avoid charges.

## Release 0.2 acceptance criteria

| Risk | Design decision | Release check |
| --- | --- | --- |
| A hung graph monopolizes a worker | Bound execution time in a supervisor. Exit on deadline so the process manager can replace it. | Kill a worker after a checkpoint. Verify a different owner finishes attempt two. Separately force a deadline. |
| A stale attempt overwrites recovery | Compare attempt number and database clock under row lock. | Block an update until after lease expiry and verify zero writes. |
| Submission response is lost | Preserve a per-submission key across transport retries. | Concurrent requests for one key return one ID. Conflicting payloads return 409. |
| Operators see stale or synthetic data | Serve the UI and authenticated telemetry from the same origin. Query recent rows with bounded windows and indexes. | Exercise the UI at desktop and phone widths, check failure states, verify a real run. |
| Deployment differs from tests | Run the image with separate PostgreSQL and Redis in CI. | Lint, format, build, test retries, failure recovery, cache, model adapter and quota. |

### Rollout and rollback

Use additive indexes so the previous version can serve during rollback. Apply large indexes concurrently before rolling out on a populated production database. Keep the graph version stable for unchanged checkpoints. Roll out workers first, then API. Observe expired leases, queue age and errors. Roll back application images together if expired leases grow or the queue stops draining. Retain PostgreSQL and disable new submissions during data recovery. Verify a restored backup in isolation before accepting traffic.

### Boundaries

Single trusted tenant. The UI has read access to incident text after API-key authentication. Never expose metrics, Redis or PostgreSQL to the public internet. External tool effects require their own idempotency keys. Live model quality, cluster behavior and sustained capacity require separate evaluations.
