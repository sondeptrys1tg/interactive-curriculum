#!/usr/bin/env bash
# Một LƯỢT thử tải lặp lại: chạy đủ các ca cho từng cấu hình, lần lượt trên CÙNG một máy.
#   bash tests/load/repeat.sh <thư mục kết quả> truoc mac-dinh thich-nghi
# Cấu hình:
#   truoc        app/ ở f5644e6: chưa có ưu tiên, token bucket và circuit breaker
#   mac-dinh     app/ hiện tại, mọi công tắc phần B để mặc định
#   thich-nghi   app/ hiện tại, AIMD + breaker theo cửa sổ + aging 260 s + full jitter
# Mỗi cấu hình dựng stack mới với volume trống. Thứ tự do nơi gọi chọn (workflow xoay vòng giữa các lượt).
# Kết quả: <thư mục>/<cấu hình>/<ca>.json, đọc bằng tests/load/summarize.py. Tin trùng hoặc mất là số liệu, không làm
# dừng lượt đo; ca nào không ghi được kết quả thì mã thoát là 1. CẢNH BÁO: script xóa volume của stack thử.
set -uo pipefail
cd "$(dirname "$0")/../.."
OUT=$(realpath -m "$1"); shift
OLD=f5644e6e8fba297749713d63fa929ddcd7816504
OLD_REF=${OLD_REF:-$OLD}
RECIPIENTS=${RECIPIENTS:-10000}
FAULT_SECONDS=${FAULT_SECONDS:-300}
CASES=${CASES:-1w:1:none 3w:3:none smtp:1:smtp-down kill:1:kill-worker redis:1:redis-restart limit:1:limit-drop flaky:1:smtp-flaky}
BASE="docker compose -f compose.yaml -f compose.test.yaml -f compose.load.yaml"
status=0
# cấu hình "truoc" tạm thay app/, nên không chạy khi app/ có thay đổi chưa commit
[ -z "$(git status --porcelain -- app)" ] || { echo "app/ có thay đổi chưa commit: commit hoặc cất đi trước"; exit 2; }

for config in "$@"; do
  export COMPOSE="$BASE" RATE_MODE=fixed BREAKER_MODE=consecutive RELAY_AGING_SECONDS=0 BACKOFF_JITTER=equal
  case "$config" in
    truoc) COMPOSE="$BASE -f compose.truoc.yaml"; git checkout -q "$OLD_REF" -- app || exit 1
           # bỏ các file mà bản cũ chưa có, để image chỉ chứa code cũ
           git diff --name-only --diff-filter=A --relative --cached "$OLD_REF" -- app | xargs -r rm -f ;;
    mac-dinh) ;;
    thich-nghi) RATE_MODE=aimd BREAKER_MODE=window RELAY_AGING_SECONDS=260 BACKOFF_JITTER=full ;;
    *) echo "cấu hình lạ: $config"; exit 2 ;;
  esac
  mkdir -p "$OUT/$config"
  echo "::group::$config: dựng stack"
  $COMPOSE down -v --remove-orphans; $COMPOSE up -d --build --wait; up=$?
  echo "::endgroup::"
  if [ $up -ne 0 ]; then
    $COMPOSE logs --tail 50; status=1
  else
    for c in $CASES; do
      IFS=: read -r name workers fault <<<"$c"
      extra=()
      case "$fault" in smtp-*) extra=(--fault-seconds "$FAULT_SECONDS") ;; esac
      echo "::group::$config: $name"
      python tests/load/fanout.py --recipients "$RECIPIENTS" --workers "$workers" --fault "$fault" "${extra[@]}" \
        --label "$config, $name" --out "$OUT/$config/$name.json" || echo "fanout trả mã $? ($config, $name)"
      echo "::endgroup::"
      [ -s "$OUT/$config/$name.json" ] || status=1
    done
    if [ "${K6:-0}" = 1 ]; then
      chmod a+rwx tests/load/out
      rm -f tests/load/out/k6-summary.json
      $COMPOSE --profile k6 run --rm k6 >/dev/null 2>&1 || echo "k6 trả mã $? ($config)"
      cp tests/load/out/k6-summary.json "$OUT/$config/k6.json" || status=1
    fi
  fi
  $COMPOSE down -v --remove-orphans
  git checkout -q HEAD -- app
done
exit $status
