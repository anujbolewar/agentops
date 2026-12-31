#!/bin/sh
set -eu
sh setup.sh
unset MODEL_CREDENTIALS_FILE
case "${1:-local}" in
  local)
    sh model.sh
    export MODEL=qwen2.5-1.5b MODEL_URL=http://inference:8080/v1/chat/completions
    docker compose --profile local up -d inference
    ;;
  demo)
    export MODEL=rules MODEL_URL=http://inference:8080/v1/chat/completions
    ;;
  remote)
    export MODEL_CREDENTIALS_FILE=.model.env
    : "${MODEL:?Export the model identifier}" "${MODEL_URL:?Export the chat completions endpoint}"
    case "$MODEL_URL" in https://*) ;; *) echo "Remote inference requires HTTPS" >&2; exit 1;; esac
    ;;
  *) echo "Usage: sh start.sh [local|remote|demo]" >&2; exit 2;;
esac
docker compose up -d --wait --wait-timeout 120 --build db redis api worker prometheus grafana
curl -fsS --retry 30 --retry-delay 2 --retry-all-errors --max-time 5 http://127.0.0.1:8181/ready
if [ "${1:-local}" = local ]; then
    docker compose exec -T worker python - <<'PY'
import time
import httpx
for _ in range(60):
    try:
        if httpx.get("http://inference:8080/health",trust_env=False).is_success:
            break
    except httpx.TransportError:
        pass
    time.sleep(2)
else:
    raise SystemExit("Inference failed to start. Check docker compose logs inference.")
PY
fi
echo "Console available at http://127.0.0.1:8181"
