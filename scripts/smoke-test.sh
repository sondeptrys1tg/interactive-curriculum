#!/usr/bin/env bash
# Kiểm tra nhanh sau khi dựng: dịch vụ AI sống và trả đúng dạng hợp đồng.
set -euo pipefail
AI_URL="${AI_URL:-http://localhost:8000}"

check() {
  local name="$1"; shift
  if out=$("$@"); then echo "OK   $name"; else echo "FAIL $name"; echo "$out"; exit 1; fi
}

check "ai /health" curl -fsS --retry 15 --retry-connrefused --retry-delay 2 "$AI_URL/health"

body='{"program":"CS","completed":["MTH101"],"plan":[{"term":2,"courses":["IT102","MTH102"]}]}'
resp=$(curl -fsS -X POST -H 'content-type: application/json' -d "$body" "$AI_URL/v1/plan/review")
echo "$resp" | grep -q '"comments"' && echo "OK   ai /v1/plan/review" || { echo "FAIL ai /v1/plan/review: $resp"; exit 1; }
echo "Smoke test passed."
