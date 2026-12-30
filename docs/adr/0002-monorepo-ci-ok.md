# 0002. Một repo cho cả nhóm, CI theo thư mục, một check bắt buộc `ci-ok`

- Trạng thái: Chấp nhận
- Ngày: 2026-10-04

## Bối cảnh

Ba người làm ba phần (web, AI, DevOps) bằng ba ngôn ngữ, làm riêng trước rồi mới ghép. Cần biết sớm khi các phần không còn khớp, nhưng không để người này phải chờ CI của người kia.

## Quyết định

- Một repo, mỗi phần một thư mục (`apps/web`, `services/ai`, `curriculum`, `services/delivery`, `infra`). (Từ 30/12/2026 không còn `apps/web`, xem ADR 0024.)
- `ci.yml` dùng bộ lọc đường dẫn: chỉ chạy job của phần có thay đổi.
- Job `ci-ok` gom kết quả mọi job và là check bắt buộc duy nhất của ruleset `main`. Thêm job mới không cần sửa ruleset.
- Web và AI ghép qua hợp đồng `contracts/ai-api.yaml`; sau khi merge, `integration.yml` dựng cả hai bằng Compose và chạy smoke test.

## Phương án đã cân nhắc

- **Mỗi phần một repo:** tách quyền rõ hơn, nhưng phải đồng bộ phiên bản hợp đồng giữa các repo và khó chạy thử cả hệ thống.
- **Ruleset liệt kê từng check:** thêm job là phải sửa ruleset, và check bị bỏ qua (do bộ lọc) sẽ chặn merge.

## Hệ quả

- PR chỉ sửa YAML chạy vài phút; PR sửa web không chờ test AI.
- `ci-ok` phải coi job bị bỏ qua là đạt và job hủy là trượt; logic này nằm trong job `ci-ok`.
