# AgentOps delivery plan

1. Compare [LangGraph](https://github.com/langchain-ai/langgraph) for execution graphs, [Celery](https://github.com/celery/celery) for competing consumers and [Temporal](https://github.com/temporalio/temporal) for durable execution. Build a small original runtime with LangGraph as a dependency.
2. Submit idempotent runs through FastAPI. Keep the queue, lease and last completed graph node in one PostgreSQL row. Use Redis for shared quotas and short-lived result reuse.
3. Exercise two workers, kill one after a checkpoint and verify the surviving worker resumes it. Check stale writes, retries and terminal errors.
4. Measure end-to-end throughput and tail latency. Provision Grafana and Prometheus. Provide Kubernetes deployments and autoscaling.
5. Publish to GitHub and run a free Docker Compose deployment. Keep model calls optional to avoid charges.
