#!/usr/bin/env bash
# CareCatalyst — SMOKE TEST (Linux / macOS / WSL2).
# Verifies the running stack end-to-end against the API:
#   health -> login (admin) -> create opportunity -> upload SYNTHETIC test PDF
#   -> verify the ingestion job reaches "pending parsing" -> cleanup.
# Credentials are read from .env (created by first-run).

set -euo pipefail
cd "$(dirname "$0")/.."

API="${CC_API_URL:-http://localhost:8000}"
EMAIL=$(grep -E '^CC_ADMIN_EMAIL=' .env | cut -d= -f2-)
PASSWORD=$(grep -E '^CC_ADMIN_INITIAL_PASSWORD=' .env | cut -d= -f2-)

fail() { echo "SMOKE TEST FAILED at: $1" >&2; exit 1; }

# 1. Health
curl -sf --max-time 5 "$API/health/ready" | grep -q '"ok"' || fail "health/ready"

# 2. Login (cookie jar)
JAR=$(mktemp)
trap 'rm -f "$JAR" "$PDF"' EXIT
curl -sf --max-time 10 -c "$JAR" -H "Content-Type: application/json" \
  -d "{\"email\": \"$EMAIL\", \"password\": \"$PASSWORD\"}" \
  "$API/api/auth/login" > /dev/null || fail "admin login"

# 3. Create opportunity
SUFFIX=$RANDOM$RANDOM
OPP=$(curl -sf --max-time 10 -b "$JAR" -H "Content-Type: application/json" \
  -d "{\"title\": \"Smoke test opportunity $SUFFIX\", \"client_name\": \"Smoke Test Client\", \"description\": \"SYNTHETIC / TEST DATA - created by scripts/smoke.sh; safe to delete.\"}" \
  "$API/api/opportunities") || fail "create opportunity"
OPP_ID=$(echo "$OPP" | python3 -c "import json,sys; print(json.load(sys.stdin)['id'])")

# 4. Upload a synthetic PDF (SYNTHETIC / TEST DATA)
PDF=$(mktemp --suffix=.pdf)
printf '%%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%%%EOF\n' > "$PDF"
RESP=$(curl -sf --max-time 15 -b "$JAR" -F "file=@$PDF;type=application/pdf" \
  "$API/api/opportunities/$OPP_ID/documents") || fail "upload document"
DOC_ID=$(echo "$RESP" | python3 -c "import json,sys; print(json.load(sys.stdin)['document']['id'])")
JOB_ID=$(echo "$RESP" | python3 -c "import json,sys; print(json.load(sys.stdin)['job_id'])")

# 5. Wait for the ingestion job to complete into "pending parsing"
STATUS=""
for _ in $(seq 1 60); do
  STATUS=$(curl -sf --max-time 5 -b "$JAR" "$API/api/jobs/$JOB_ID" \
    | python3 -c "import json,sys; print(json.load(sys.stdin)['status'])")
  [ "$STATUS" = "completed" ] && break
  sleep 0.5
done
[ "$STATUS" = "completed" ] || fail "ingestion job completed (got '$STATUS')"

EXTRACTION=$(curl -sf --max-time 5 -b "$JAR" "$API/api/documents/$DOC_ID" \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['extraction_status'])")
[ "$EXTRACTION" = "pending_parsing" ] || fail "document pending_parsing (got '$EXTRACTION')"

# 6. Cleanup: archive the smoke opportunity (best-effort)
curl -s -o /dev/null --max-time 5 -b "$JAR" -H "Content-Type: application/json" \
  -d '{"to_stage": "Archived"}' \
  "$API/api/opportunities/$OPP_ID/transitions" || true

echo "SMOKE TEST PASSED: health, auth, opportunity, upload, ingestion job, honest 'pending parsing' status."
