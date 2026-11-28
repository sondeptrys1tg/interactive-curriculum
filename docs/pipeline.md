# Thiết kế pipeline

Tài liệu này mô tả các giai đoạn CI/CD. Bức tranh toàn hệ thống (bên liên quan, các khối, triển khai, thuộc tính chất lượng) ở [architecture.md](architecture.md); lý do của từng lựa chọn ở [adr/](adr/).

## Ý tưởng chính

Nhóm có 3 phần làm song song: web (Dev), AI và DevOps. Pipeline được thiết kế để mỗi phần **được kiểm tra độc lập**, nhưng **luôn biết sớm** khi các phần không còn ghép được với nhau:

1. **Monorepo + CI theo thư mục**: CI chỉ chạy phần có thay đổi, gom về một check bắt buộc `ci-ok` ([ADR 0002](adr/0002-monorepo-ci-ok.md)).
2. **Hợp đồng API** (`contracts/ai-api.yaml`): điểm ghép duy nhất giữa web và AI. AI bị CI kiểm tra là đúng hợp đồng; web phát triển với AI giả sinh từ hợp đồng.
3. **Ghép liên tục**: sau mỗi lần merge, web + AI được dựng bằng Docker Compose và chạy smoke test.
4. **Curriculum-as-Code**: dữ liệu chương trình đào tạo đi qua cùng quy trình PR, kiểm tra và phát hành như code ([ADR 0001](adr/0001-curriculum-as-code.md)).

## Các giai đoạn

```
 Issue form ──► curriculum-requests.yml ──► PR yeu-cau/<n>            (người không biết Git)
                                               │
 Pull Request ─────────────────────────────────┴──────────────────────────────┐
   changes ─┬─ web:          npm ci → lint → test → build → docker build       │
            ├─ ai:           pip → ruff → pytest → docker build                │
            ├─ contract:     gọi AI theo hợp đồng, kiểm response               │  ci.yml
            ├─ curriculum:   validate.py + Rego (so 2 bản), ví dụ sai phải đỏ, │
            │                comment đánh giá tác động lên PR                  │
            ├─ publish-e2e:  dựng thử PDF, báo cáo, tin tức, RSS, WordPress    │
            └─ delivery:     Compose + Mailpit + chat giả, test e2e có tiêm lỗi │
   ci-ok  ← gom kết quả, check bắt buộc của ruleset main                        │
 ──────────────────────────────────────────────────────────────────────────────┘
        │ merge vào main
        ├──► integration.yml: compose up → smoke test → push GHCR → Trivy
        ├──► terraform-github.yml (nếu sửa infra/terraform/github): apply
        └──► curriculum-autotag.yml: version đổi → tag <ngành>-<phiên bản>
                   │
                   ▼
 curriculum-publish.yml ──────────────────────────────────────────────────────┐
   build:   validate → changelog → impact → export JSON/HTML → report → news   │
            → PDF → manifest SHA-256 + chữ ký Sigstore → site.tar.gz           │
   deploy:  GitHub Pages (environment github-pages, chỉ tag *-*.*)             │
   verify:  đọc lại trang thật, từng file khớp manifest, đúng phiên bản        │
   release: GitHub Release kèm báo cáo, trang đã build, manifest, chữ ký       │
   wordpress: tự bỏ qua khi chưa có secret                    (verify xanh)    │
   notify:  Teams, Telegram, email từng người bị ảnh hưởng     (verify xanh)    │
   incident: verify đỏ → Release lỗi, issue sự cố, gọi rollback                │
 ──────────────────────────────────────────────────────────────────────────────┘
        │ verify đỏ
        ▼
 curriculum-rollback.yml: Release tốt gần nhất → kiểm tra chữ ký + SHA-256
   → deploy lại đúng file đó → kiểm tra trang → comment kết quả, thời gian khôi phục

 Thứ Hai 8h: terraform-github.yml plan → lệch thì mở issue drift
```

## Lộ trình

| Giai đoạn | Việc | Trạng thái |
|---|---|---|
| 0. Khung | Monorepo, CI theo thư mục, `ci-ok`, ruleset `main` | Xong |
| 1. Curriculum-as-Code | Dữ liệu thật 4 ngành, validate + Rego, đánh giá tác động, phát hành lên Pages, thông báo chọn lọc | Xong |
| 2. Người không biết Git | Issue form, bot mở PR, tự gắn tag | Xong |
| 3. Cấu hình dưới dạng code | Terraform cho cài đặt GitHub, drift hằng tuần | Xong |
| 3b. Phát hành tin cậy | Manifest ký Sigstore, kiểm tra sau deploy, tự rollback (ADR 0009) | Xong |
| 4. Gửi tin tin cậy | Dịch vụ outbox + Redis Streams, test e2e; publish gửi qua dịch vụ khi có `DELIVERY_URL`, dự phòng gửi thẳng (ADR 0010) | Xong phần code; chờ máy chủ (giai đoạn 5) |
| 4b. Đồng bộ hệ thống đích | Worker đối soát đưa LMS về đúng phiên bản mới nhất, kiểm tra Pages, LMS sập không rollback, bắt lệch do sửa tay (ADR 0012) | Xong phần code; LMS thật chưa có (đang dùng LMS giả trong test) |
| 5. Chạy trên máy chủ | Terraform tạo máy Azure, Ansible cài và deploy, CD có tự quay về image cũ (ADR 0011); sau đó Grafana, SLO | Xong phần code, chờ tài khoản Azure; Grafana, SLO chưa làm |
| 6. Đo lường | Số liệu kiểu DORA cho phát hành curriculum, so với quy trình thủ công | Chưa làm |
| 7. Ghép với Dev, AI | Web dùng JSON trên Pages và bộ luật; Postgres cho kế hoạch học; staging chung | Chờ Dev, AI |

## Khi stack thật khác bản giữ chỗ

- **Web chuyển sang Next.js/React + backend riêng**: nếu tách frontend và backend thành 2 thư mục, thêm một filter và một job vào `ci.yml` theo mẫu job `web`, rồi thêm service vào Compose.
- **Thêm database**: thêm service `postgres` vào Compose với healthcheck. Migration chạy như một bước trước smoke test.
- **AI cần GPU hoặc mô hình nặng**: runner miễn phí của GitHub không có GPU. Để CI chỉ test logic với mô hình nhỏ hoặc mock, còn mô hình thật được tải lúc deploy.
