# 0004. Luật kiểm tra viết bằng cả Python và Rego

- Trạng thái: Chấp nhận
- Ngày: 2026-10-24

## Bối cảnh

Luật (tiên quyết, 14-24 tín chỉ mỗi kỳ chính, tối đa 12 kỳ hè, điều kiện luận văn) cần chạy ở ba nơi: CI, backend của web, và trình duyệt khi sinh viên kéo thả. Viết lại ba lần bằng ba ngôn ngữ thì sẽ lệch nhau.

## Quyết định

- Giữ `validate.py` (đã chạy, dễ đọc) và viết thêm `policy/curriculum.rego` với cùng thông báo lỗi.
- CI chạy cả hai và so kết quả (`tools/policy_check.py --compare`); lệch thì đỏ.
- Rego được chọn vì OPA biên dịch được sang WebAssembly để chạy trong trình duyệt và có SDK cho backend.

## Phương án đã cân nhắc

- **Chỉ Python:** đơn giản nhất, nhưng web phải viết lại bằng JavaScript.
- **Chỉ Rego:** một nguồn duy nhất, nhưng thông báo lỗi và công cụ quanh Python đã có sẵn, chuyển hẳn tốn công mà chưa có người dùng Rego.

## Hệ quả

- Thí nghiệm tiêm lỗi: 985 trường hợp, hai bản khớp 985/985; 874 dữ liệu sai đều bị bắt, 0/111 dữ liệu đúng bị báo nhầm.
- Mỗi lần sửa luật phải sửa ở hai nơi; bước so sánh trong CI là thứ giữ hai bản không lệch.
- Phần WASM cho trình duyệt chưa làm.
