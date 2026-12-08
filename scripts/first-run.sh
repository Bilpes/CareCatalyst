#!/usr/bin/env bash
# CareCatalyst — FIRST-TIME setup (Linux / macOS / WSL2 bash).
# Run once from the repository root:
#   bash scripts/first-run.sh
#
# What it does:
#   1. Checks Docker is running
#   2. Creates .env with freshly generated local secrets (never committed)
#   3. Builds and starts the stack (SQL Server, Qdrant, API, frontend)
#   4. Waits until /health/ready passes
#   5. Prints the URLs and the seeded admin login
#
# Daily use after this: bash scripts/dev-up.sh (see README).

set -euo pipefail
cd "$(dirname "$0")/.."

gen() {
  local n="${1:-40}"
  python3 - "$n" <<'PY' 2>/dev/null || head -c "$n" /dev/urandom | base64 | tr -d '+/=' | head -c "$n"
import secrets, sys
print(secrets.token_urlsafe(48)[: int(sys.argv[1])])
PY
}

wait_ready() {
  local deadline=$((SECONDS + 300))
  while [ $SECONDS -lt $deadline ]; do
    if curl -sf -o /dev/null --max-time 3 http://localhost:8000/health/ready; then
      return 0
    fi
    sleep 3
  done
  return 1
}

echo "== CareCatalyst first-time setup =="

if ! docker info >/dev/null 2>&1; then
  echo "Docker is not running. Start Docker (or WSL2 + Docker Engine), then re-run this script." >&2
  exit 1
fi

if [ -f .env ]; then
  echo ".env already exists — keeping it. (Delete it and re-run to regenerate everything.)"
else
  echo "Generating .env with fresh local secrets..."
  read -r SA_PASSWORD APP_PASSWORD MIG_PASSWORD SESSION_KEY ADMIN_PASS <<EOF
$(printf 'Cc!%s\nCc!%s\nCc!%s\n%s\nAdmin-%s9!\n' "$(gen 20)" "$(gen 20)" "$(gen 20)" "$(gen 48)" "$(gen 14)")
EOF
  sed -e "s|^MSSQL_SA_PASSWORD=.*|MSSQL_SA_PASSWORD=${SA_PASSWORD}|" \
      -e "s|^SQLSERVER_PASSWORD=.*|SQLSERVER_PASSWORD=${APP_PASSWORD}|" \
      -e "s|^SQLSERVER_MIGRATE_PASSWORD=.*|SQLSERVER_MIGRATE_PASSWORD=${MIG_PASSWORD}|" \
      -e "s|^APP_SESSION_SECRET=.*|APP_SESSION_SECRET=${SESSION_KEY}|" \
      -e "s|^CC_ADMIN_INITIAL_PASSWORD=.*|CC_ADMIN_INITIAL_PASSWORD=${ADMIN_PASS}|" \
      .env.example > .env
  echo ".env created (git-ignored)."
fi

echo "Building and starting the stack (first build takes several minutes)..."
docker compose up -d --build

echo "Waiting for the API to become healthy..."
if ! wait_ready; then
  echo "API did not become healthy in time. Inspect: docker compose logs -f api migrator" >&2
  exit 1
fi

ADMIN_EMAIL=$(grep -E '^CC_ADMIN_EMAIL=' .env | cut -d= -f2-)
echo ""
echo "== CareCatalyst is up =="
echo "  Web UI:        http://localhost:3000"
echo "  API health:    http://localhost:8000/health"
echo "  Admin login:   ${ADMIN_EMAIL}"
echo "  Admin password: (stored in .env as CC_ADMIN_INITIAL_PASSWORD)"
echo ""
echo "Next steps:"
echo "  1. Open http://localhost:3000 and log in with the admin credentials."
echo "  2. Create team members via Admin > Users (each gets a role)."
echo "  3. Create your first opportunity and upload an RFP."
echo "  4. Optional: docker compose --profile llm up -d ollama   # local model runtime"
echo "  5. Smoke test any time: bash scripts/smoke.sh"
