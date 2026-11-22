# 0006. Dịch vụ gửi tin dùng outbox trong Postgres và Redis Streams

- Trạng thái: Chấp nhận, chưa nối vào workflow publish
- Ngày: 2026-11-18

## Bối cảnh

`notify.py` gửi thẳng từ runner của Actions: SMTP hoặc Telegram lỗi giữa chừng thì một phần người nhận không có tin, chạy lại thì người đã nhận bị gửi trùng, và không có nhật ký ai đã nhận. Với vài nghìn sinh viên và giới hạn tốc độ của từng kênh, cách này không đủ tin cậy.

## Quyết định

- Publish gửi một sự kiện CloudEvents ký HMAC tới API của dịch vụ.
- API tính danh sách người nhận và ghi từng tin vào bảng outbox trong cùng một transaction; khóa `tag|kênh|người nhận` là duy nhất nên gửi sự kiện lại không tạo tin trùng.
- Relay đọc outbox, **commit trước rồi mới** đẩy vào Redis Streams `deliveries:<kênh>`.
- Mỗi kênh một nhóm worker: giới hạn tốc độ riêng, thử lại có backoff, lấy lại tin của worker chết bằng `XAUTOCLAIM`, quá số lần thì chuyển `dead`.
- Khi nối vào publish sẽ có đường lùi: dịch vụ không trả lời (`send_event.py` thoát mã 2) thì gửi thẳng như cũ.

## Phương án đã cân nhắc

- **Chỉ thêm retry vào `notify.py`:** đơn giản, nhưng vẫn không có trạng thái bền và vẫn trùng khi chạy lại.
- **RabbitMQ / NATS JetStream:** đúng việc hơn Redis, nhưng thêm một hệ thống để vận hành; Redis Streams có consumer group và đủ cho quy mô này.
- **Dịch vụ email có sẵn (Brevo, SES):** giải quyết email nhưng không giải quyết Telegram, Teams và việc chọn người nhận.

## Hệ quả

- Test e2e: 334 người nhận, 205 tin, giết worker giữa chừng vẫn 0 mất, 0 trùng.
- Cần một máy chủ chạy liên tục (VPS) và người trực; đây là thành phần đầu tiên không phải "miễn phí, không cần trực".
- Danh sách người nhận chuyển từ YAML trong Git sang Postgres, giảm lộ dữ liệu cá nhân.
