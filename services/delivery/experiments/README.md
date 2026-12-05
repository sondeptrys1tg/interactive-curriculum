# Số liệu thử tải (phần 2)

Mỗi file JSON là một lần chạy `tests/load/fanout.py` (cách chạy: README của dịch vụ, mục "Chịu tải"). Cùng một bộ
dữ liệu cố định seed: 10.000 người nhận, 4 ngành (cs, ce, ne, ds) phát hành **cùng lúc**, máy chủ giả giới hạn tốc độ
theo từng tài khoản (Telegram 30/giây, Zalo 20/giây, Messenger 40/giây, Discord 5 yêu cầu/2 giây). Thử lại như chạy
thật: 2 giây, gấp đôi, tối đa 8 lần. Chạy trên một máy (Docker Compose), ngày 2026-12-05.

| File | Code | Ca |
|---|---|---|
| `truoc-1w.json` | main sau phần 1 (f5644e6) | 1 worker mỗi kênh |
| `truoc-3w.json` | như trên | 3 worker mỗi kênh cá nhân |
| `truoc-smtp.json` | như trên | máy chủ email trả 451 cho mọi thư trong 5 phút |
| `truoc-kill.json` | như trên | `docker kill` worker email lúc đã gửi 30%, bật lại sau 5 giây |
| `truoc-redis.json` | như trên | khởi động lại Redis lúc đã gửi 30% |
| `sau-1w.json` | PR phần 2: ưu tiên, chọn trước trong SQL; **chưa có** token bucket và breaker của SON | 1 worker mỗi kênh |
| `sau-k6-links.json` | như trên | k6 ~85 yêu cầu/giây trong 90 giây vào `/preferences`, `/confirm` |

## Kết quả

Ô "chờ SON" điền sau khi có `app/ratelimit.py` và `app/breaker.py` (chạy lại đúng ca đó, lưu `sau-<ca>.json`).

| Chỉ số | Trước | Sau | Ghi chú |
|---|---|---|---|
| Tin tạo ra từ 4 sự kiện | 11.044 + 1.234 mục bản tin tuần | 11.044 + 1.234 | Số tin khớp với `messages.plan()` trên toàn bộ người nhận ở mọi lần chạy |
| `POST /events` chậm nhất (4 cùng lúc) | 1,52 s | 0,97 s | Chọn trước người nhận trong SQL |
| Nạp 10.000 người (`/subscribers/import`) | 0,72 s | 0,61 s | Không phải điểm nghẽn, giữ nguyên `executemany` |
| Tới tin cuối, 1 worker | 143 s | 142 s | Zalo là kênh chậm nhất: 2.113 tin, 15 tin/giây cho cả hai khoa |
| p95 email: sinh viên có môn bị đổi / người theo dõi ngành | 43 s / 46 s | **24 s / 43 s** | Hàng ưu tiên + relay giữ stream ngắn |
| 3 worker: số lần nền tảng trả 429 | 3.753 | chờ SON | Token bucket chung cho mọi worker của tài khoản |
| 3 worker: lần thử bị phí | 3.646 | chờ SON | |
| 3 worker: tới tin cuối | 140 s | chờ SON | Xô theo tài khoản: mỗi khoa 15/giây thay vì chia nhau 15/giây |
| Máy chủ email lỗi 5 phút: tin dead | 0 | chờ SON | Mọi thư đã tới lần thử 7-8/8: lỗi lâu thêm khoảng 1 phút là thư bắt đầu chết |
| Máy chủ email lỗi 5 phút: lần thử bị phí | 45.689 (≈ 6,6 lần mỗi thư) | chờ SON | Breaker mở thì không gọi, không tính lần thử |
| Máy chủ email lỗi 5 phút: tới thư cuối | 411 s | chờ SON | |
| Kill worker email: mất / trùng | 0 / 0 | | Worker bật lại lấy lại tin chưa ACK (XAUTOCLAIM) |
| Khởi động lại Redis: mất / trùng | 0 / 1 | | 1 tin Zalo trùng: đúng đảm bảo "ít nhất một lần" (ADR 0006) |
| k6 `/preferences`, `/confirm`: p95 / lỗi | | 3,6 ms / 0% (7.599 yêu cầu) | Ngưỡng: p95 < 500 ms, lỗi < 1% |

## Cách đọc cho báo cáo

- **Trước/sau phải cùng máy, cùng seed, cùng cấu hình** (`compose.load.yaml`). Số tuyệt đối phụ thuộc máy; so sánh
  tương đối mới có ý nghĩa. Workflow **Delivery load** (chạy tay, `scenario = matrix`) chạy đủ các ca trên cùng một
  máy GitHub và ghi bảng vào Summary.
- Máy chủ email "sập" được giả bằng chế độ chaos của Mailpit (trả 451 cho mọi thư), không dừng container (lý do:
  ADR 0017).
- Phần viết bởi ai: kịch bản tải, ưu tiên, chọn trước SQL, chỗ cắm và số liệu "trước" do Claude viết và đo; token
  bucket và circuit breaker do SON viết (cột "Sau" của các dòng tương ứng).
