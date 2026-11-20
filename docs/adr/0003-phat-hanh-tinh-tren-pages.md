# 0003. Phát hành thành trang tĩnh trên GitHub Pages

- Trạng thái: Chấp nhận
- Ngày: 2026-11-15 (thay WordPress làm kênh chính)

## Bối cảnh

Buổi họp 26/10 yêu cầu mỗi lần phát hành có bài viết và PDF. Đã thử WordPress: WordPress.com miễn phí không có Application Password, tự chạy WordPress cần VPS và bảo trì. Trang khoa và Moodle cần lấy tin tự động.

## Quyết định

- Workflow publish dựng toàn bộ đầu ra thành file tĩnh và deploy lên GitHub Pages: trang từng ngành, JSON, PDF, báo cáo thay đổi, bài tin `tin-tuc/<tag>.html`.
- Tin được xuất thêm dạng RSS (`feed.xml`), JSON Feed (`news.json`) và trang nhúng (`embed.html`), để nơi khác tự kéo về.
- WordPress giữ lại làm kênh tùy chọn: job `wordpress` tự bỏ qua khi chưa có secret.
- Environment `github-pages` chỉ nhận deploy từ tag khớp `*-*.*`.

## Phương án đã cân nhắc

- **WordPress tự chạy trên VPS:** giao diện quen thuộc, nhưng thêm một máy chủ phải vá lỗi và sao lưu chỉ để đăng bài.
- **Blogger API:** miễn phí, nhưng phụ thuộc OAuth refresh token và không chứa được JSON, PDF.

## Hệ quả

- Chi phí 0, không có máy chủ nào phải trực. Web của Dev đọc thẳng JSON trên Pages.
- Pages là công khai: tuyệt đối không đưa dữ liệu cá nhân vào đầu ra (CI kiểm tra bài tin không chứa email).
- Không có trang quản trị để sửa bài sau khi đăng; sửa thì phát hành phiên bản mới.
