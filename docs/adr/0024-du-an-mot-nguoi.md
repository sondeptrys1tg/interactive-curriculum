# 0024. Dự án một người: bỏ khung web nhóm, SON phụ trách toàn bộ repo

- Trạng thái: Chấp nhận
- Ngày: 2026-12-30
- Người quyết định: SON

## Bối cảnh

Repo được dựng từ 10/2026 cho nhóm 3 người: web kéo thả của sinh viên (Dev, `apps/web`), dịch vụ AI và DevOps (SON).
Tới cuối 12/2026:

- `apps/web` vẫn chỉ là khung mẫu (47 dòng). Giao diện thật là cổng web `services/portal` (ADR 0019).
- `services/ai` do SON và Claude viết (ADR 0015). Không có commit nào từ hai thành viên còn lại.
- CODEOWNERS còn các tên giả `@dev-user` và `@ai-user`. CI và Dependabot vẫn chạy cho `apps/web` dù phần này không dùng.

## Quyết định

Đổi thành dự án một người:

- Bỏ thư mục `apps/web` cùng job `web` trong `ci.yml`, web trong Compose ghép, image web trong `integration.yml` và
  Dependabot npm/docker của `apps/web`. Smoke test giờ chỉ gọi dịch vụ AI.
- CODEOWNERS: SON phụ trách mọi thư mục.
- Giữ nguyên Release API (`contracts/release-api.yaml`, ADR 0019) và hợp đồng AI (`contracts/ai-api.yaml`). Đây là bằng
  chứng hệ thống tách được giao diện: web nào sau này cũng ghép được mà không phải sửa lõi.

## Ghép lại với nhóm sau này

Phần đã bỏ vẫn còn trong lịch sử Git. Lấy lại ở commit `8ebbe81dd8ce446ed696b3d8ad408bb61cd7e5a0` (main trước khi bỏ):

```bash
git checkout 8ebbe81dd8ce446ed696b3d8ad408bb61cd7e5a0 -- apps/web
git show 8ebbe81dd8ce446ed696b3d8ad408bb61cd7e5a0:.github/workflows/ci.yml        # job "web" và filter "web" cần thêm lại
git show 8ebbe81dd8ce446ed696b3d8ad408bb61cd7e5a0:.github/workflows/integration.yml
git show 8ebbe81dd8ce446ed696b3d8ad408bb61cd7e5a0:infra/compose/docker-compose.yml
git show 8ebbe81dd8ce446ed696b3d8ad408bb61cd7e5a0:.github/dependabot.yml
git show 8ebbe81dd8ce446ed696b3d8ad408bb61cd7e5a0:scripts/smoke-test.sh
```

Khi ghép, web gọi Release API thay vì tự xử lý dữ liệu môn học. Thêm dòng `/apps/web/ @<github-của-Dev>` vào CODEOWNERS.

## Hệ quả

- CI nhẹ hơn một job, Dependabot bớt hai nguồn PR.
- Báo cáo và README mô tả đúng thực tế: một người làm, có Claude hỗ trợ. Phần SON tự viết bằng tay (A, B, S) ghi rõ trong ADR
  và tài liệu thuật toán.
- Phạm vi đề tài đổi từ nhóm sang một người: SON cần thầy hướng dẫn đồng ý.
