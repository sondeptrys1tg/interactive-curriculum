# Thiết kế pipeline

## Ý tưởng chính

Nhóm có 3 phần làm song song: web (Dev), AI và DevOps. Pipeline được thiết kế để mỗi phần **được kiểm tra độc lập**, nhưng **luôn biết sớm** khi các phần không còn ghép được với nhau. Có 3 cơ chế giữ cho việc này:

1. **Monorepo + CI theo thư mục**: một repo, nhưng CI chỉ chạy phần có thay đổi. Dev không phải chờ test AI, và ngược lại.
2. **Hợp đồng API** (`contracts/ai-api.yaml`): là điểm ghép duy nhất giữa web và AI. AI bị CI kiểm tra là đúng hợp đồng. Web phát triển với AI giả sinh từ chính hợp đồng đó.
3. **Ghép liên tục**: sau mỗi lần merge, toàn hệ thống được dựng bằng Docker Compose và chạy smoke test. Nhờ vậy lỗi ghép lộ ra trong ngày, không phải đợi đến tuần cuối.

## Các giai đoạn

```
 Pull Request ─────────────────────────────────────────────────────────────┐
   changes ─┬─ web:        npm ci → lint → test → build → docker build      │
            ├─ ai:         pip → ruff → pytest → docker build               │  ci.yml
            ├─ contract:   gọi AI theo hợp đồng, kiểm response              │
            └─ curriculum: validate.py (+ ví dụ sai phải bị chặn)           │
   ci-ok  ← gom kết quả, là check bắt buộc để merge                         │
 ───────────────────────────────────────────────────────────────────────────┘
        │ merge vào main
        ▼
 Integration ──────────────────────────────────────────────────────────────┐
   docker compose up --wait → smoke-test.sh (web → ai)                      │  integration.yml
   qua → build & push image ghcr.io/<repo>/{web,ai}:<sha> → Trivy scan      │
 ───────────────────────────────────────────────────────────────────────────┘
        │ (giai đoạn sau)
        ▼
 CD ───────────────────────────────────────────────────────────────────────┐
   staging: tự deploy image :<sha> mới nhất (VPS + Compose, hoặc k3s/Argo CD)
   production: khi gắn tag vX.Y.Z, có bước duyệt tay (GitHub Environments)  │
 ───────────────────────────────────────────────────────────────────────────┘

 Gắn tag cs-2026.2 ──► curriculum-publish.yml: validate → changelog → (sau này) build web/PDF → deploy → thông báo
```

## Lộ trình

| Giai đoạn | Việc của DevOps | Việc của Dev/AI | Xong khi |
|---|---|---|---|
| **0. Khung** (bây giờ) | Tạo repo, đẩy khung này lên, bật branch protection, CODEOWNERS | Đọc README, chốt hợp đồng API bản đầu | PR thử chạy `ci-ok` xanh |
| **1. Làm riêng** | Nhập dữ liệu curriculum thật; thêm Postgres vào Compose | Dev thay web giữ chỗ, dùng AI giả. AI thay logic giữ chỗ | Mỗi phần có CI xanh với code thật |
| **2. Ghép** | Smoke test đi qua luồng thật (kéo thả → submit → nhận xét) | Sửa lệch hợp đồng nếu có | Integration xanh trên main |
| **3. CD** | Staging tự deploy; production theo tag có duyệt | | Có URL staging cho cả nhóm thử |
| **4. Publish curriculum** | Build web/PDF, deploy, gửi thông báo qua hàng đợi | Web hiển thị môn mở kỳ này | Demo được luồng publish |

## Khi stack thật khác bản giữ chỗ

- **Web chuyển sang Next.js/React + backend riêng**: nếu tách frontend và backend thành 2 thư mục, thêm một filter và một job vào `ci.yml` theo mẫu job `web`, rồi thêm service vào Compose.
- **Thêm database**: thêm service `postgres` vào Compose với healthcheck. Migration chạy như một bước trước smoke test.
- **AI cần GPU hoặc mô hình nặng**: runner miễn phí của GitHub không có GPU. Hãy để CI chỉ test logic với mô hình nhỏ hoặc mock, còn mô hình thật được tải lúc deploy.
