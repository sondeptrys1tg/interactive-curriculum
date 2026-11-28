# Ansible: cài và chạy Delivery Service trên máy chủ

Máy do [Terraform Azure](../terraform/azure/README.md) tạo. Playbook này cài mọi thứ trong máy và chạy Delivery Service bằng Docker Compose. Chạy lại bao nhiêu lần cũng ra cùng một kết quả. Bình thường không ai chạy tay: workflow `Delivery deploy` gọi nó sau mỗi lần merge có đổi `services/delivery` hoặc thư mục này ([ADR 0011](../../docs/adr/0011-delivery-service-tren-azure.md)).

| Role | Làm gì |
|---|---|
| `base` | Cập nhật Ubuntu, tự cài bản vá bảo mật, tường lửa ufw (chỉ 22, 80, 443), fail2ban chặn dò SSH, 2 GiB swap (máy B1s chỉ có 1 GiB RAM) |
| `docker` | Docker Engine và Compose plugin từ kho chính thức của Docker, giới hạn kích thước log |
| `delivery` | Chép `compose.yaml`, `compose.prod.yaml`, `Caddyfile` vào `/opt/delivery`; tạo `.env` (quyền 600) từ secret; đăng nhập GHCR bằng token ngắn hạn của job, kéo image, `docker compose up --wait`, chờ `/healthz` báo `ok`; ghi image đang chạy vào `/opt/delivery/IMAGE`; lịch sao lưu Postgres mỗi đêm |

**Tự quay về bản cũ.** Nếu bản mới không lên (container chết, healthcheck không qua trong `delivery_wait_timeout` giây), role `delivery` in log, sửa `.env` về image ghi trong `IMAGE` và chạy lại, rồi báo lỗi để workflow đỏ. Máy vẫn chạy bản cũ.

## Biến

Secret đọc từ biến môi trường của máy chạy Ansible (trong workflow là secret của GitHub), không ghi vào repo:

| Biến môi trường | Bắt buộc | Dùng cho |
|---|---|---|
| `DELIVERY_POSTGRES_PASSWORD`, `DELIVERY_SECRET`, `DELIVERY_ADMIN_TOKEN` | Có | Postgres, khóa HMAC của sự kiện publish, token quản trị |
| `GHCR_USER`, `GHCR_TOKEN` | Khi kéo image private | Đăng nhập GHCR (workflow dùng `GITHUB_TOKEN` của job) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TEAMS_WEBHOOK_URL` | Không | Kênh gửi; kênh thiếu thì worker của kênh đó bỏ qua |
| `LMS_URL`, `LMS_TOKEN` | Không | LMS cần đồng bộ (worker `sync`, ADR 0012); trống thì chỉ kiểm tra trang Pages |

Biến Ansible (`-e`): `delivery_image` (bắt buộc), `delivery_domain` (mặc định là tên máy trong inventory), `delivery_pull` (`false` khi image đã có sẵn trong máy, như trong CI), `delivery_wait_timeout` (mặc định 180).

## Chạy tay

```bash
cd infra/ansible
pip install ansible-core==2.21.6
export DELIVERY_POSTGRES_PASSWORD=... DELIVERY_SECRET=... DELIVERY_ADMIN_TOKEN=...
ansible-playbook -i "<VPS_HOST>," -u deploy --private-key id_deploy site.yml \
  -e delivery_image=ghcr.io/sondeptrys1tg/interactive-curriculum/delivery:<commit>
# chỉ deploy lại, bỏ qua cập nhật hệ điều hành và Docker:
ansible-playbook ... site.yml --tags delivery -e delivery_image=...
```

## Test trong CI

Job `delivery` của `ci.yml` chạy chính playbook này trên runner (`-c local`, `DOMAIN=localhost`, Caddy dùng chứng chỉ nội bộ):

1. deploy image vừa build: `https://localhost/healthz` phải `ok`, `/metrics` phải trả 404 từ bên ngoài, phải có lịch sao lưu;
2. deploy một image hỏng (thoát ngay khi chạy): Ansible phải báo lỗi, `IMAGE` và `.env` phải trở lại image cũ, `/healthz` vẫn `ok`.
