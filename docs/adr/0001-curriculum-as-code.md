# 0001. Chương trình đào tạo là dữ liệu YAML trong Git, phát hành bằng tag

- Trạng thái: Chấp nhận
- Ngày: 2026-09-28 (dữ liệu thật từ 2026-10-06)

## Bối cảnh

Chương trình đào tạo được soạn trong Word/PDF. Không có lịch sử sửa, không kiểm tra tự động, không biết phiên bản nào đang có hiệu lực. Đề tài là DevOps nên cần một "artifact" để kiểm tra, phát hành và theo dõi giống như phần mềm.

## Quyết định

- Mỗi ngành là một file YAML (`curriculum/data/programs/<ngành>.yaml`) có trường `version`; danh mục môn dùng chung ở `catalog.yaml`. Cấu trúc được khóa bằng JSON Schema.
- Một lần phát hành = một tag Git `<ngành>-<phiên bản>`, ví dụ `cs-2026.5`. Tag chỉ được gắn trên `main`, do workflow tự gắn khi `version` đổi.
- Mọi đầu ra (HTML, JSON, PDF, tin tức, email) đều sinh từ YAML tại tag đó, không ai sửa đầu ra bằng tay.

## Phương án đã cân nhắc

- **Cơ sở dữ liệu + trang quản trị:** sửa tiện hơn, nhưng mất lịch sử và quy trình duyệt của Git, và phải tự xây phần quản trị.
- **Giữ Word/PDF, chỉ tự động gửi tin:** ít thay đổi, nhưng không kiểm tra được nội dung.

## Hệ quả

- Có lịch sử đầy đủ, so sánh hai phiên bản bất kỳ (`diff.py`, `impact.py`), quay lại phiên bản cũ.
- Người không biết Git không sửa trực tiếp được; giải quyết bằng [ADR 0005](0005-issue-form-cho-nguoi-khong-dung-git.md).
- Tag gắn sai commit sẽ phát hành sai dữ liệu (đã xảy ra với `cs-2026.2`, `cs-2026.5` bản đầu). Vì vậy tag do workflow gắn, không gắn tay.
