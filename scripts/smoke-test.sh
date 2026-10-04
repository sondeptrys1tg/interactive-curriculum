#!/usr/bin/env bash
# Kiểm tra nhanh sau khi ghép: các dịch vụ sống và nói chuyện được với nhau.
set -euo pipefail
WEB_URL="${WEB_URL:-http://localhost:3000}"
AI_URL="${AI_URL:-http://localhost:8000}"

check() {
  local name="$1"; shift
  if out=$("$@"); then echo "OK   $name"; else echo "FAIL $name"; echo "$out"; exit 1; fi
}

check "web /health" curl -fsS "$WEB_URL/health"
check "ai /health"  curl -fsS "$AI_URL/health"

body='{"program":"CS","completed":["MTH101"],"plan":[{"term":2,"courses":["IT102","MTH102"]}]}'
resp=$(curl -fsS -X POST -H 'content-type: application/json' -d "$body" "$WEB_URL/api/plan/review")
echo "$resp" | grep -q '"comments"' && echo "OK   web → ai /api/plan/review" || { echo "FAIL web → ai: $resp"; exit 1; }
echo "Smoke test passed."
