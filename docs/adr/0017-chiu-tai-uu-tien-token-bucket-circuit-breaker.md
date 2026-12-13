# 0017. Chịu tải: ưu tiên tin, token bucket theo tài khoản, circuit breaker theo khoa và kênh

- Trạng thái: Chấp nhận (đủ code từ 2026-12-13)
- Ngày: 2026-12-05
- Người viết code: Claude viết kịch bản tải, ưu tiên, chỗ cắm và test đặc tả. `app/ratelimit.py` (TokenBucket) và
  `app/breaker.py` (CircuitBreaker) lúc đầu để SON tự viết; ngày 2026-12-13 SON đổi ý (hoàn thiện khung trước, nâng
  cấp sau) nên Claude viết cả hai

## Bối cảnh

Buổi họp 30/11 đặt mục tiêu 10.000 người nhận và nhiều khoa. Đo trên code sau phần 1 (`tests/load/fanout.py`,
4 ngành phát hành cùng lúc, số liệu ở `services/delivery/experiments/`) cho thấy bốn vấn đề:

1. **Giới hạn tốc độ tính theo worker, nền tảng tính theo tài khoản.** `RATE_PER_SEC` giãn cách trong từng worker.
   Thêm worker để gửi nhanh hơn thì tốc độ thật nhân lên và nền tảng trả 429: 3 worker mỗi kênh nhận hàng nghìn lần
   429, mỗi lần là một lần thử bị phí. Ngược lại, một worker gửi cho hai khoa vẫn chỉ đi một tốc độ dù mỗi khoa có
   giới hạn riêng.
2. **Lỗi kéo dài làm tin chết dần.** Thử lại 8 lần với backoff mũ hết khoảng 4 phút. Máy chủ email lỗi 5 phút thì
   gần như mọi thư trong hàng thành `dead`, phải gửi lại bằng tay.
3. **Tin quan trọng xếp sau tin theo dõi.** Relay đẩy hết tin vào Redis Streams ngay, stream là hàng đợi vào trước ra
   trước: sinh viên có môn bị đổi chờ ngang người chỉ theo dõi ngành.
4. **`POST /events` đọc cả 10.000 người lên Python** để chọn vài nghìn người liên quan.

## Quyết định

1. **Kịch bản tải cố định seed, chạy được ở máy và trong CI.** 10.000 người theo tỉ lệ thật (90% sinh viên, kênh
   Zalo 30%, Messenger 20%, Telegram 10%, 15% chọn bản tin tuần), 4 sự kiện cùng lúc, máy chủ giả có giới hạn tốc độ
   theo từng tài khoản như nền tảng thật, tiêm lỗi (máy chủ email trả 451, kill worker, khởi động lại Redis). Số tin
   tạo ra được so với `messages.plan()` chạy trên toàn bộ người nhận, mất/trùng đếm ở phía nhận (Mailpit theo
   Message-ID, máy chủ giả theo người nhận). CI chạy 1.000 người ở mỗi PR; workflow **Delivery load** chạy 10.000 người
   và bảng so sánh khi cần.
2. **Chọn trước người nhận trong SQL** (`messages.candidates()`): điều kiện là tập cha của những người `pick()` chọn
   (ngành, chế độ "mọi lần", môn bị đổi/kéo theo/đổi đề cương), `pick()` vẫn quyết định cuối cùng nên không đổi kết quả.
3. **Ưu tiên bằng cột `priority` và giữ stream ngắn.** 0 trực tiếp và thư xác nhận, 1 gián tiếp, giảng viên, kênh
   chung, 2 theo dõi cả ngành, 3 bản tin tuần. Relay lấy theo `(priority, id)` và chỉ đẩy thêm vào stream của một kênh
   khi số tin worker chưa xong ở đó (lag + pending của consumer group) dưới `RELAY_MAX_BACKLOG`. Phần lớn tin nằm ở
   Postgres, nơi sắp xếp được, nên tin trực tiếp tới sau vẫn chen lên trước.
4. **Token bucket trong Redis, một xô cho mỗi tài khoản gửi** (`ratelimit:<kênh>:<khoa>`; Discord thêm ngành vì giới
   hạn theo webhook). Tính bằng một script Lua với giờ của Redis (`TIME`), nên mọi worker của cùng tài khoản dùng chung
   một xô và đồng hồ của từng máy worker không quan trọng. Hết token thì worker không ACK, chờ rồi xử lý lại chính tin
   đó; không tính là một lần thử. Redis lỗi thì cho gửi (nền tảng trả 429 thì đã có thử lại).
5. **Circuit breaker cho mỗi (khoa, kênh), trong bộ nhớ của từng worker.** Mở thì không gọi kênh và hoãn tin
   `BREAKER_RESET_SECONDS` mà không tăng số lần thử; nửa mở cho một lần gọi thử. Chỉ lỗi tạm thời (`RetryLater`, lỗi
   lạ) được tính; lỗi vĩnh viễn là lỗi của người nhận. Tài khoản của khoa A hỏng không làm dừng khoa B.
6. **Hai lớp lõi tách file, cắm qua `app/guards.py`.** Chỗ cắm nhập thử hai file; thiếu file nào thì chạy như trước.
   Đặc tả là `tests/test_ratelimit.py` (11 test, cần Redis) và `tests/test_breaker.py` (12 test). Token bucket tính
   trong một script Lua (đọc, nạp lại, trừ, ghi trong một bước) với giờ của Redis (`TIME`), nên nhiều worker trên
   nhiều máy dùng chung một xô và không lệch đồng hồ. Breaker có `clock` truyền vào để test không phải ngủ.

## Phương án đã cân nhắc

- **Giữ giãn cách trong worker, chia `RATE_PER_SEC` cho số worker:** phải sửa cấu hình mỗi lần đổi số worker, và vẫn
  không tách được giới hạn của từng khoa.
- **Token bucket trong bộ nhớ worker:** không cần Redis nhưng mỗi worker một xô, đúng vấn đề 1.
- **Breaker dùng chung qua Redis:** mọi worker cùng mở/đóng một lúc, nhưng thêm một lần gọi Redis cho mỗi tin và một
  điểm hỏng nữa. Breaker riêng mỗi worker chỉ tốn thêm vài lần gọi thử (mỗi worker tự phát hiện), chấp nhận được.
- **Mỗi mức ưu tiên một stream, worker đọc stream ưu tiên cao trước:** đúng thứ tự hơn khi tin đã vào Redis, nhưng gấp
  4 số stream, consumer group và chỗ lấy lại tin của worker chết. Giới hạn hàng đợi ở relay đủ cho mục tiêu và ít đổi.
- **Kafka hoặc RabbitMQ có hàng ưu tiên:** thêm một hệ thống phải vận hành (ADR 0006 đã chọn Postgres + Redis).
- **Dừng hẳn container Mailpit để giả máy chủ email sập:** tên máy biến mất khỏi DNS của Docker nên mỗi lần thử phải chờ
  tra DNS (khác máy chủ thật sập là từ chối kết nối ngay), và mất hộp thư nên không đếm được mất/trùng. Dùng chế độ
  chaos của Mailpit (trả 451 cho mọi thư).

## Hệ quả

- Cột `deliveries.priority` và chỉ mục `deliveries_ready (channel, priority, id) WHERE status = 'pending'`; relay chạy
  một câu lệnh cho mỗi kênh mỗi vòng thay vì một câu cho cả bảng.
- Stream của mỗi kênh không còn chứa hàng chục nghìn tin chờ; tin chờ nằm ở Postgres (`pending`), xem được bằng
  `GET /events/{id}`.
- `RATE_PER_SEC` đổi nghĩa khi có `app/ratelimit.py`: từ "của một worker" thành "của một tài khoản".
- Số liệu trước/sau và cách đọc: `services/delivery/experiments/README.md`.
