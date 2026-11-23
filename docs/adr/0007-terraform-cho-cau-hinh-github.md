# 0007. Cài đặt repo GitHub quản lý bằng Terraform, state trên HCP Terraform

- Trạng thái: Chấp nhận
- Ngày: 2026-11-18

## Bối cảnh

Pipeline phụ thuộc vào các cài đặt bấm tay: ruleset `main`, nguồn Pages, luật tag của environment, quyền `GITHUB_TOKEN`. Sửa sai một cài đặt là phát hành hỏng mà không có dấu vết. Chưa có máy chủ nên chưa cần Terraform cho hạ tầng.

## Quyết định

- `infra/terraform/github` quản lý các cài đặt đó bằng provider `integrations/github`; lần đầu `import` những gì đã bấm tay.
- Không quản lý bản thân repo (tránh lỡ xóa) và không lưu giá trị secret (chỉ kiểm tra tên).
- State lưu trên HCP Terraform gói Free, Execution Mode Local: plan và apply chạy trên Actions, HCP chỉ giữ state và khóa.
- PR thì plan và comment; merge thì apply; mỗi thứ Hai kiểm tra drift và mở issue nếu lệch.

## Phương án đã cân nhắc

- **State trong repo hoặc artifact:** không có khóa, dễ ghi đè.
- **Script `gh api`:** không có plan để duyệt trước, không phát hiện drift.

## Hệ quả

- Đổi cài đặt phải qua PR, có lịch sử. Drift được phát hiện trong tối đa 7 ngày.
- Cần một fine-grained PAT có quyền Administration; token hết hạn thì workflow đỏ cho đến khi thay.
- Lần đầu apply lộ ra lỗi cấu hình tay cũ (luật tag gõ nhầm `*-*,*`).
