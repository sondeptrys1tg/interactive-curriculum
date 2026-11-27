# 0010. Publish gửi thông báo qua Delivery Service, gửi thẳng làm dự phòng

- Trạng thái: Chấp nhận
- Ngày: 2026-11-27

## Bối cảnh

Delivery Service (ADR 0006) có outbox chống trùng, thử lại, hàng chết, nhật ký và trang tự hủy nhận, nhưng publish vẫn gửi thẳng bằng `notify.py` từ runner. Chạy lại publish (ví dụ sau một lần rollback, ADR 0009) thì mọi người nhận lại tin, và không có nhật ký ai đã nhận.

Dịch vụ cần một máy chạy liên tục (Postgres phải giữ trạng thái giữa các lần phát hành). Máy chủ đó chưa có, và nếu sau này nó chết thì thông báo không được mất.

## Quyết định

1. Bước gửi của publish là `curriculum/tools/send_notifications.sh`, CI chạy đúng script này.
2. Có biến repo `DELIVERY_URL`: nạp `subscribers.yaml` (`send_event.py import`), gửi sự kiện CloudEvents ký HMAC (`send_event.py event`, id = tag), rồi `send_event.py wait` hỏi `GET /events/<tag>` tới khi mọi tin `sent` hoặc `dead` (tối đa 10 phút) và ghi bảng theo kênh vào Summary. Có tin `dead` thì job đỏ; hết giờ hoặc không đọc được trạng thái chỉ cảnh báo, vì dịch vụ vẫn tiếp tục gửi.
3. Không có `DELIVERY_URL`, hoặc dịch vụ không nhận (mã thoát 2: mất kết nối, sai chữ ký, lỗi 5xx): gửi thẳng bằng `notify.py` như trước, kèm cảnh báo trong Summary.
4. Zalo chưa có trong dịch vụ nên vẫn gửi thẳng (`notify.py --channels zalo`).

## Phương án đã cân nhắc

- **Bỏ hẳn `notify.py`:** mỗi lần máy chủ chết là mất thông báo của cả đợt phát hành.
- **Dựng dịch vụ tạm trong job publish:** không cần máy chủ, nhưng Postgres mất sau mỗi lần chạy nên không chống trùng giữa hai lần chạy, không có nhật ký, không có trang tự hủy nhận.
- **Publish không chờ kết quả:** nhanh hơn, nhưng người phát hành không biết đợt gửi có lỗi hay không.

## Hệ quả

- Merge thay đổi này không đổi gì cho tới khi đặt `DELIVERY_URL`; đặt xong thì chạy lại publish cùng tag không gửi trùng.
- `subscribers.yaml` vẫn là nguồn danh sách người nhận; dịch vụ giữ lựa chọn kênh và trạng thái hủy của từng người khi nạp lại.
- Nạp lại chỉ thêm hoặc cập nhật người nhận: xóa một người khỏi `subscribers.yaml` không xóa họ khỏi dịch vụ. Muốn ngừng gửi cho ai thì người đó tự hủy qua link trong email (hoặc quản trị sửa trong Postgres).
- CI (`services/delivery/tests/publish_path.py`) kiểm tra ba đường trên stack Compose thật: qua dịch vụ đủ email, chạy lại không có email mới, tắt API thì gửi thẳng vẫn đủ email.
- Cần ba cấu hình mới khi có máy chủ: biến `DELIVERY_URL`, secret `DELIVERY_SECRET`, `DELIVERY_ADMIN_TOKEN`.
