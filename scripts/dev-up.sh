#!/usr/bin/env bash
# CareCatalyst — DAILY RUN (Linux / macOS / WSL2).
# Starts the stack (or reuses already-running containers) and waits until the
# API is healthy. Data persists in Docker volumes; nothing is reset.

set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
  echo ".env not found. Run 'bash scripts/first-run.sh' first (one-time setup)." >&2
  exit 1
fi

docker compose up -d

deadline=$((SECONDS + 180))
while [ $SECONDS -lt $deadline ]; do
  if curl -sf -o /dev/null --max-time 3 http://localhost:8000/health/ready; then
    echo "== CareCatalyst is ready =="
    echo "  Web UI:     http://localhost:3000"
    echo "  API health: http://localhost:8000/health"
    exit 0
  fi
  sleep 3
done
echo "API not healthy yet. Check: docker compose ps; docker compose logs -f api" >&2
exit 1
