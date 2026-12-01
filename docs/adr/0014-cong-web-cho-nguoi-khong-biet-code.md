# 0014. Cổng web cho người không biết code; Git vẫn là nơi lưu và CI vẫn là người gác

- Trạng thái: Chấp nhận
- Ngày: 2026-12-01

## Bối cảnh

Buổi họp 30/11: hệ thống phải dùng được cho nhiều khoa, và người dùng cuối là người không biết code, không có
tài khoản GitHub. Thầy đề xuất các bên tự "kéo" hệ thống về để đẩy chương trình của mình, còn DevOps chỉ quản
trị và giám sát. Issue form (ADR 0005) đã bỏ được Git nhưng vẫn cần tài khoản GitHub, người dùng phải gõ mã môn
và chỉ thấy lỗi sau khi bot chạy xong.

## Quyết định

1. **Một ứng dụng web riêng (`services/portal`)**: đăng nhập bằng link gửi qua email, bảng các kỳ kéo thả,
   form sửa đề cương, xem trước kết quả kiểm tra và tác động ngay trên trang, rồi gửi duyệt.
2. **Git vẫn là nguồn sự thật.** Mỗi yêu cầu thành một nhánh `cong-web/<số>` và một Pull Request; người duyệt bấm
   "Phát hành" thì cổng web merge qua API, chỉ khi `ci-ok` xanh. Gắn tag, publish, thông báo vẫn do workflow có sẵn.
3. **Không viết lại luật.** Cổng web gọi đúng `apply_request.py`, `validate.py`, `impact.py` mà CI dùng.
4. **Nhiều khoa (tenant) và duyệt bốn mắt** trong cơ sở dữ liệu của cổng web: khoa sở hữu ngành, vai trò
   biên tập viên/người duyệt, người tạo không tự phát hành. Khoa mới tự đăng ký, quản trị duyệt.
5. **Hai chế độ kho**: `local` (repo git trên máy, để thử và cho CI) và `github` (PR thật, token fine-grained).

## Phương án đã cân nhắc

- **Tiếp tục issue form:** không cần làm gì thêm nhưng vẫn bắt có tài khoản GitHub, không xem trước được.
- **Cổng web ghi thẳng vào cơ sở dữ liệu, bỏ Git:** dễ làm hơn, nhưng mất lịch sử, review, CI, tag và toàn bộ
  pipeline publish/đối soát đã kiểm chứng.
- **Decap CMS / Netlify CMS trên Git:** sửa được YAML qua web nhưng không hiểu kỳ học, tín chỉ, tác động, và vẫn
  cần đăng nhập GitHub hoặc dịch vụ trung gian.
- **Fork repo cho mỗi khoa:** đúng nghĩa "kéo về" nhất, nhưng mỗi khoa phải tự giữ Actions, secret, đồng bộ luật;
  để dành khi có khoa muốn tự vận hành (reusable workflow).

## Hệ quả

- Người dùng chỉ cần email trường. Lỗi hiện ngay khi kéo thả, kèm gợi ý bằng lời thường.
- Thêm một dịch vụ phải vận hành (Postgres, secret, token GitHub). Token chỉ có quyền Contents, Pull requests, Checks.
- Mọi PR từ cổng web do một tài khoản bot mở; người yêu cầu thật nằm ở `Requested-by:` trong commit và trong nhật ký.
- Khóa git đang trong bộ nhớ một tiến trình. Chạy nhiều bản sau load balancer cần khóa trong Postgres.
- Dữ liệu tải lên (Excel/JSON) và đăng ký nhận thông báo chưa có trong cổng web.
