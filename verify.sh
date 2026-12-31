#!/bin/sh
# Run on a disposable Compose deployment only. The recovery test kills a worker.
set -eu
sh setup.sh
export MODEL=rules STEP_DELAY=2 LEASE_SECONDS=4
docker compose up -d --wait --wait-timeout 120 --build api worker
curl -fsS --retry 30 --retry-delay 1 --retry-all-errors --max-time 5 http://127.0.0.1:8181/ready
python tests/exercise.py recover
for check in fencing deadlines quota model public_demo; do
    docker compose exec -T api python - < "tests/$check.py"
done
python tests/concurrency.py
python tests/browser.py
