#!/usr/bin/env bash
# Gửi thông báo của một bản phát hành (docs/adr/0010-publish-gui-qua-delivery-service.md).
#
# Có DELIVERY_URL: nạp danh sách người nhận và gửi sự kiện cho Delivery Service, rồi chờ dịch vụ gửi xong.
#   Chạy lại cùng tag thì dịch vụ trả "duplicate", không ai nhận tin hai lần.
# Không có DELIVERY_URL, hoặc dịch vụ không nhận: gửi trực tiếp bằng notify.py như trước (đường dự phòng).
# Zalo chưa có trong dịch vụ nên luôn gửi trực tiếp (nếu đã cấu hình).
#
# Chạy trong thư mục curriculum/:
#   PROG=cs VERSION=2026.7 PAGE_URL=https://<user>.github.io/<repo>/ bash tools/send_notifications.sh
# Biến khác: ARTICLE_URL, DELIVERY_URL, DELIVERY_SECRET, DELIVERY_ADMIN_TOKEN, SUBSCRIBERS (subscribers.yaml),
#   CHANGES (changes.json), REPORT (compare.json), WAIT_SECONDS (600), SEND_EVENT (đường dẫn send_event.py),
#   và secret của từng kênh cho notify.py (xem đầu tools/notify.py).
# Ghi "via=dich-vu" hoặc "via=truc-tiep" vào $GITHUB_OUTPUT (nếu có), tóm tắt vào $GITHUB_STEP_SUMMARY (nếu có).
# Mã thoát: 0 đã gửi · 1 có tin gửi thất bại.
set -uo pipefail

: "${PROG:?thiếu PROG}" "${VERSION:?thiếu VERSION}" "${PAGE_URL:?thiếu PAGE_URL}"
SUMMARY="${GITHUB_STEP_SUMMARY:-/dev/null}"
SEND_EVENT="${SEND_EVENT:-../services/delivery/send_event.py}"
SUBSCRIBERS="${SUBSCRIBERS:-subscribers.yaml}"
CHANGES="${CHANGES:-changes.json}"
REPORT="${REPORT:-compare.json}"
TAG="$PROG-$VERSION"
# Không có WordPress thì tin nhắn và email gắn link bài tin trên Pages
ARTICLE_URL="${ARTICLE_URL:-${PAGE_URL}tin-tuc/${TAG}.html}"
LINKS=(--site-url "${PAGE_URL}${PROG}.html" --pdf-url "${PAGE_URL}pdf/${PROG}.pdf" --article-url "$ARTICLE_URL")

via=truc-tiep
if [ -n "${DELIVERY_URL:-}" ]; then
  base="${DELIVERY_URL%/}"
  if ADMIN_TOKEN="${DELIVERY_ADMIN_TOKEN:-}" python "$SEND_EVENT" import --url "$base/subscribers/import" "$SUBSCRIBERS" \
     && DELIVERY_SECRET="${DELIVERY_SECRET:-}" python "$SEND_EVENT" event --url "$base/events" \
          --program "$PROG" --version "$VERSION" --changes "$CHANGES" --report "$REPORT" "${LINKS[@]}"; then
    via=dich-vu
  else
    echo "::warning::Delivery Service không nhận sự kiện $TAG, chuyển sang gửi trực tiếp."
  fi
fi
if [ -n "${GITHUB_OUTPUT:-}" ]; then echo "via=$via" >> "$GITHUB_OUTPUT"; fi

if [ "$via" = dich-vu ]; then
  echo "### Thông báo $TAG: gửi qua Delivery Service" >> "$SUMMARY"
  python tools/notify.py --program "$PROG" --version "$VERSION" --changes "$CHANGES" --report "$REPORT" \
    --subscribers "$SUBSCRIBERS" "${LINKS[@]}" --channels zalo
  zalo=$?
  ADMIN_TOKEN="${DELIVERY_ADMIN_TOKEN:-}" python "$SEND_EVENT" wait --url "$base/events/$TAG" \
    --timeout "${WAIT_SECONDS:-600}" --summary "$SUMMARY"
  case $? in
    0) rc=0 ;;
    1) echo "::error::Delivery Service có tin gửi thất bại cho $TAG (xem Summary)."; rc=1 ;;
    2) echo "::warning::Không đọc được trạng thái gửi của $TAG (thiếu DELIVERY_ADMIN_TOKEN?). Dịch vụ vẫn gửi."; rc=0 ;;
    *) echo "::warning::Delivery Service chưa gửi xong $TAG trong thời gian chờ; dịch vụ vẫn tiếp tục thử lại."; rc=0 ;;
  esac
  [ "$zalo" -ne 0 ] && rc=1
  exit "$rc"
fi

echo "### Thông báo $TAG: gửi trực tiếp" >> "$SUMMARY"
python tools/notify.py --program "$PROG" --version "$VERSION" --changes "$CHANGES" --report "$REPORT" \
  --subscribers "$SUBSCRIBERS" "${LINKS[@]}" | tee -a "$SUMMARY"
exit "${PIPESTATUS[0]}"
