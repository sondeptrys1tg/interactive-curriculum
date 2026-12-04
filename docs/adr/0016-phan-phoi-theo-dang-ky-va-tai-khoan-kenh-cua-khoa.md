# 0016. Phân phối theo đăng ký: chủ đề, xác nhận hai bước, bản tin tuần, tài khoản kênh của từng khoa

- Trạng thái: Chấp nhận
- Ngày: 2026-12-04
- Người viết code: Claude (theo yêu cầu của SON; phần 2 "chịu tải" do SON tự viết)

## Bối cảnh

Buổi họp 30/11: hệ thống phải phục vụ nhiều khoa, khoảng 10.000 người dùng, nhiều kênh Việt Nam (Zalo, Messenger)
và cho người dùng tự đăng ký. Trước đây người nhận do quản trị nạp từ `subscribers.yaml`, chỉ ba kênh
(email, Telegram, Teams) dùng một tài khoản chung trong biến môi trường. Muốn có Zalo OA hay trang Facebook thì người
làm đồ án phải tự đứng tên tài khoản nhà phát triển cho mọi khoa: không thực tế, và token của khoa này nằm chung với
khoa khác.

## Quyết định

1. **Đăng ký theo chủ đề.** Mỗi người có `mode` (chỉ khi liên quan tới môn của tôi / mọi lần phát hành của ngành đã
   chọn), `programs`, `courses`, `frequency` (ngay / mỗi tuần). Thêm loại `follower` (trưởng khoa, cố vấn, phụ huynh).
   Việc "liên quan" vẫn do `personal_emails()` của `notify.py` quyết định, không viết lại logic thứ hai.
2. **Tự đăng ký có xác nhận hai bước.** `/subscribe` chỉ hỏi email; người mới ở trạng thái chưa xác nhận và không nhận
   gì cho tới khi bấm nút trong thư. Xác nhận bằng POST (nút), không bằng GET (link), vì trình quét link của hộp thư mở
   mọi link. Email đã có thì không đổi lựa chọn của người đó, chỉ gửi lại thư; mỗi người tối đa một thư mỗi
   `CONFIRM_COOLDOWN_SECONDS`. Trang trả lời giống nhau dù email đã có hay chưa.
3. **Hủy một chạm theo RFC 8058.** Email có `List-Unsubscribe` và `List-Unsubscribe-Post`; `POST /unsubscribe` nhận
   nút "Hủy đăng ký" của Gmail/Outlook. Gmail và Yahoo yêu cầu điều này với người gửi số lượng lớn từ 2024.
4. **Bản tin tuần là dữ liệu, không phải hẹn giờ gửi.** Người chọn "mỗi tuần" có một dòng trong `digest_items` cho mỗi
   lần phát hành (ghi cùng giao dịch với outbox). Tiến trình `digest` gom thành một tin mỗi kênh, ghi vào outbox và đánh
   dấu đã gom trong cùng một giao dịch, nên chạy lại không gửi trùng. Lịch tính theo "lần gom gần nhất đã tới", nên máy
   tắt đúng giờ thì bật lên vẫn chạy bù.
5. **Ba kênh mới: Discord (webhook kênh của ngành), Zalo OA và Messenger (tin riêng).** Mỗi kênh có cách phân loại lỗi
   riêng (Zalo báo lỗi trong body dù HTTP 200; Messenger theo mã lỗi Graph API; Discord có `retry_after` số thực).
   Zalo và Messenger nhận bản ngắn (tối đa 900 ký tự) kèm link chi tiết và link đổi cách nhận.
6. **Mỗi khoa tự mang tài khoản kênh của mình (BYO).** Bảng `channel_accounts(faculty, channel)` lưu cấu hình đã mã hóa
   bằng Fernet; khóa `CHANNEL_SECRET_KEY` nằm trong biến môi trường, không trong DB hay Git. Người duyệt của khoa nhập
   trên cổng web (`/khoa/<mã>`), dịch vụ kiểm tra cấu hình, che khi hiện lại, ghi nhật ký. Thứ tự dùng: tài khoản khoa →
   tài khoản chung → kênh "chưa kết nối" (không tạo tin, trả số tin thiếu trong `unavailable_channels`).
7. **Token hỏng là lỗi của tài khoản, không phải của tin.** Lỗi xác thực (401, Zalo "access token", Messenger 190,
   SMTP 535...) đánh dấu tài khoản khoa `failing`; tin chờ, không tăng số lần thử, không thành `dead`. Khoa dán token mới
   thì tin đang chờ được gửi ngay. Zalo có refresh token thì worker tự gia hạn trước khi báo lỗi.
8. **Chống SSRF.** Webhook do khoa nhập chỉ nhận địa chỉ https của Discord hoặc Microsoft; địa chỉ API của Zalo,
   Messenger, Telegram lấy từ cấu hình hệ thống, không từ cấu hình khoa. `ALLOW_ANY_WEBHOOK_HOST=1` chỉ dùng trong test.

## Phương án đã cân nhắc

- **Một tài khoản Zalo/Messenger chung do nhóm đồ án đứng tên:** nhanh cho demo nhưng một khoa hỏng token thì mọi khoa
  dừng, và không ai ngoài nhóm đồ án quản lý được. Giữ lại làm "tài khoản chung" dự phòng.
- **Lưu token trong GitHub Secrets / Vault:** Secrets không đọc được lúc chạy từ dịch vụ; Vault đúng hơn nhưng thêm một
  hệ thống phải vận hành. Fernet + khóa ngoài DB đủ cho quy mô hiện tại; có thể thay bằng KMS sau mà không đổi bảng.
- **Xác nhận bằng link GET:** đơn giản nhưng bị trình quét link xác nhận thay người dùng.
- **Hàng đợi riêng cho bản tin tuần (gửi trễ):** khó biết đã gom chưa; bảng `digest_items` đếm và kiểm tra được.
- **Tự đăng ký Zalo/Messenger:** cần webhook "người dùng quan tâm OA / nhắn trang" để biết user id; để bước sau. Hiện
  địa chỉ Zalo/Messenger đến từ danh sách khoa nạp vào.

## Hệ quả

- Thêm 6 bảng/cột (xem `app/schema.sql`, mục "Phân phối theo đăng ký"); người nhận cũ giữ nguyên, coi như đã xác nhận.
- Mất `CHANNEL_SECRET_KEY` là mất mọi tài khoản kênh của khoa (khoa phải nhập lại); đổi khóa bằng "khóa_mới,khóa_cũ".
- Phần 2 (chịu tải: token bucket theo tài khoản, circuit breaker, ưu tiên) do SON tự viết, cắm vào `worker.process`.
- Test: `tests/test_distribution.py` (đơn vị), `tests/distribution_e2e.py` (Docker, chạy trong CI), portal
  `tests/test_delivery_link.py`.
