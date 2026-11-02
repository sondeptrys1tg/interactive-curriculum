#!/usr/bin/env bash
# Cài WordPress có HTTPS trên VPS Ubuntu mới (DigitalOcean, Azure, ...). Chạy bằng root:
#   (repo private: từ máy mình chạy  scp -r infra/vps <user>@<IP>:~/  rồi trên VPS:  cd ~/vps)
#   bash setup.sh                        # tên miền mặc định <IP>.sslip.io, không cần mua tên miền
#   DOMAIN=ten-mien-cua-ban bash setup.sh   # nếu đã có tên miền trỏ về IP của VPS
# Chạy lại an toàn: giữ dữ liệu, chỉ cấp Application Password mới (mật khẩu cũ hết hiệu lực).
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v docker > /dev/null; then
  echo "== Cài Docker"
  curl -fsSL https://get.docker.com | sh
fi

# VPS 1 GB RAM: thêm 1 GB swap để MariaDB + WordPress không bị hết bộ nhớ
if [ "$(swapon --show | wc -l)" -eq 0 ] && [ ! -f /swapfile ]; then
  echo "== Tạo swap 1 GB"
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile > /dev/null && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

if [ ! -f .env ]; then
  IP=$(curl -fsS4 https://api.ipify.org)
  DOMAIN=${DOMAIN:-${IP//./-}.sslip.io}
  cat > .env <<ENV
DOMAIN=$DOMAIN
ADMIN_EMAIL=${ADMIN_EMAIL:-admin@$DOMAIN}
ADMIN_PASSWORD=$(openssl rand -base64 18 | tr -d '/+=')
DB_PASSWORD=$(openssl rand -hex 16)
ENV
  chmod 600 .env
fi
set -a; . ./.env; set +a

if command -v ufw > /dev/null && ufw status | grep -q active; then
  ufw allow 80/tcp > /dev/null; ufw allow 443/tcp > /dev/null
fi

echo "== Khởi động WordPress tại https://$DOMAIN"
docker compose up -d --wait db wordpress
docker compose up -d caddy
APP_PASSWORD=$(docker compose run --rm -T setup | tail -1)

echo "== Chờ chứng chỉ HTTPS"
for i in $(seq 1 30); do
  curl -fsS -o /dev/null "https://$DOMAIN/" && break
  sleep 4
done
curl -fsS -o /dev/null "https://$DOMAIN/" || echo "!! Chưa vào được https://$DOMAIN. Xem: docker compose logs caddy"

cat <<OUT

================ XONG ================
Website:          https://$DOMAIN
Trang quản trị:   https://$DOMAIN/wp-admin   (admin / $ADMIN_PASSWORD)

Thêm 3 secret vào GitHub (Settings → Secrets and variables → Actions):
  WP_URL           https://$DOMAIN
  WP_USER          publisher
  WP_APP_PASSWORD  $APP_PASSWORD
======================================
OUT
