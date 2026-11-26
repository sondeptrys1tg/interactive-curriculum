# 0005. Người không biết Git sửa qua issue form, bot mở PR

- Trạng thái: Chấp nhận
- Ngày: 2026-11-02

## Bối cảnh

Người sửa chương trình thật là phòng đào tạo và khoa, không dùng Git. Nhưng mọi thay đổi vẫn phải đi qua PR để có kiểm tra, đánh giá tác động và lịch sử ([ADR 0001](0001-curriculum-as-code.md)).

## Quyết định

- 3 issue form: sửa đề cương môn, đổi kỳ học, phát hành phiên bản. Form có ô chọn sẵn để hạn chế nhập sai.
- `curriculum-requests.yml` đọc form, `tools/apply_request.py` sửa YAML và mở PR `yeu-cau/<số issue>`; lỗi thì comment vào issue.
- Vì PR do `GITHUB_TOKEN` tạo không tự kích hoạt CI, bot gọi CI bằng `workflow_dispatch`.
- Merge xong thì tag và publish tự chạy, không ai phải gắn tag.

## Phương án đã cân nhắc

- **Sửa YAML trên giao diện web GitHub:** không cần code, nhưng người dùng phải hiểu cấu trúc YAML.
- **Mẫu Excel:** quen thuộc hơn với cả một phiên bản, nhưng mỗi lần sửa nhỏ phải gửi cả file. Đã thêm (PR #47) như kênh phụ cho bên ngoài gửi cả phiên bản: CI chuyển Excel sang JSON, kiểm tra và báo cáo, nhưng chưa ghi vào `data/`, nên issue form vẫn là đường phát hành chính.
- **Trang quản trị riêng:** dễ dùng nhất, nhưng phải tự làm đăng nhập và phân quyền.

## Hệ quả

- Đã chạy thật: `cs-2026.5` phát hành từ issue form ngày 15/11.
- Người duyệt PR vẫn cần quyền ghi repo. Chưa kiểm tra ai được phép mở yêu cầu; cần thêm danh sách người được phép nếu mở rộng.
