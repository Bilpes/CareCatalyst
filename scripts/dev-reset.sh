#!/usr/bin/env bash
# CareCatalyst — RESET (Linux / macOS / WSL2). DELETES ALL LOCAL DATA.
# Stops the stack and removes Docker volumes (SQL Server, Qdrant, documents).
# The .env file is kept; delete it manually to regenerate credentials.

set -euo pipefail
cd "$(dirname "$0")/.."

echo "This will DELETE all CareCatalyst local data:"
echo "  SQL Server database, Qdrant collections, uploaded documents, logs."
read -r -p "Type DELETE to continue: " answer
if [ "$answer" != "DELETE" ]; then
  echo "Cancelled. Nothing was deleted."
  exit 0
fi
docker compose down -v
echo "Reset complete. Start fresh with: bash scripts/first-run.sh"
