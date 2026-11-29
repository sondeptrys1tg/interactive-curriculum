# 0013. Website WordPress của trường được đối soát bằng workflow định kỳ, không ghi đè sửa tay

- Trạng thái: Chấp nhận
- Ngày: 2026-11-29

## Bối cảnh

Trường đã chọn WordPress làm website. Publish đăng lên đó một lần (`tools/wordpress.py`, job `wordpress`): bài tin của phiên bản, PDF trên Media, trang cố định `chuong-trinh-<ngành>`. Nếu website sập hoặc sai mật khẩu đúng lúc phát hành, job đỏ, thông báo vẫn gửi (dùng link bài trên Pages), nhưng sau đó không có gì đăng lại. Website cũng do người khác quản lý: có thể có người xóa bài, khôi phục bản cũ của trang, hoặc sửa chữ khi duyệt.

ADR 0012 đã có cách đối soát cho LMS trong Delivery Service, nhưng dịch vụ đó cần máy chủ, và tài khoản Azure chưa tạo được.

## Quyết định

1. **Workflow định kỳ thay cho worker.** `wordpress-reconcile.yml` chạy mỗi 3 giờ trên GitHub Actions, không cần máy chủ. Mỗi ngành lấy bản phát hành tốt mới nhất (Release không phải pre-release), dữ liệu và báo cáo dựng lại từ tag, PDF lấy từ Release, rồi gọi `wordpress.py --reconcile`.
2. **Cái gì thiếu thì đăng lại, cái gì cũ thì cập nhật.** Thiếu PDF, bài viết hoặc trang: tạo lại. Trang ghi phiên bản khác (đọc từ thuộc tính `data-curriculum-tag`): cập nhật.
3. **Sửa tay không bị ghi đè tự động.** Nội dung khác nhưng vẫn đúng phiên bản thì chỉ báo. Khác với LMS ở ADR 0012: website có người duyệt và biên tập, ghi đè tự động sẽ xóa mất công của họ. Ghi đè chỉ khi bấm tay với `fix_drift`.
4. **Không đổi trạng thái bài đã có.** Khoa đăng bài nháp thì đối soát không đưa bài về nháp.
5. **Báo bằng một issue, sửa nội dung thay vì comment.** Còn ngành chưa khớp thì mở hoặc cập nhật issue "WordPress lệch so với bản phát hành", khớp hết thì đóng. Website không trả lời chỉ là cảnh báo, không làm workflow đỏ, để không gửi email lỗi mỗi 3 giờ.
6. **Mã thoát rõ nghĩa.** `wordpress.py --reconcile`: 0 khớp hoặc đã sửa, 2 không gọi được website, 3 còn chỗ sửa tay.

## Phương án đã cân nhắc

- **Thêm WordPress làm một đích `push` trong worker `sync` (ADR 0012):** đúng mô hình hơn và phản ứng nhanh hơn, nhưng cần máy chủ. Khi có máy Azure có thể chuyển sang, `wordpress.py --reconcile` dùng lại được.
- **Thử lại ngay trong job publish (retry vài lần):** không giúp khi website sập lâu, và không bắt được việc bị xóa sau đó.
- **Luôn ghi đè cho giống repo:** đơn giản nhưng xóa mất chỉnh sửa của người duyệt.
- **Plugin phía WordPress tự kéo dữ liệu từ Pages:** phải cài plugin trên website của trường, khó xin quyền hơn một tài khoản Editor.

## Hệ quả

- Website lỗi lúc phát hành thì chậm nhất khoảng 3 giờ sau khi sống lại sẽ có đủ bài, PDF và trang đúng bản.
- Mỗi lần chạy khoảng 1-2 phút Actions, khoảng 8 lần mỗi ngày. Repo private thì tính vào 2000 phút miễn phí mỗi tháng (Pro có 3000).
- So nội dung dùng code `wordpress.py` hiện tại với dữ liệu của tag. Nếu sau này đổi cách dựng nội dung bài, lần đối soát đầu sẽ báo "sửa tay" cho bài cũ; chạy một lần với `fix_drift`.
- Trang đăng trước khi có dấu `data-curriculum-tag` vẫn đọc được phiên bản từ dòng "Phiên bản hiện hành".
