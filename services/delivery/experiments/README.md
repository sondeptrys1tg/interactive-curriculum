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
| `sau-1w.json` | PR phần 2: ưu tiên, chọn trước trong SQL; **chưa có** token bucket và breaker | 1 worker mỗi kênh |
| `sau-k6-links.json` | như trên | k6 ~85 yêu cầu/giây trong 90 giây vào `/preferences`, `/confirm` |
| `sau-1w-gh.json` | PR #111 (b46286e): có token bucket và circuit breaker, 429 không mở breaker | 1 worker mỗi kênh, máy GitHub |
| `sau-3w.json` | như trên | 3 worker mỗi kênh cá nhân, máy GitHub |
| `sau-smtp.json` | như trên | máy chủ email trả 451 trong 5 phút, máy GitHub |
| `sau-kill.json` | như trên | kill worker email lúc đã gửi 30%, máy GitHub |
| `sau-redis.json` | như trên | khởi động lại Redis lúc đã gửi 30%, máy GitHub |

Các file `sau-*` của PR #111 đo bằng workflow **Delivery load** (`scenario = matrix`, lần chạy 49132939211, ngày
2026-12-13) trên máy GitHub, không phải máy đo "trước". Để so được, `sau-1w-gh.json` chạy lại ca 1 worker trên cùng
máy GitHub: tới tin cuối 141,6 s, gần như bằng 142-143 s ở máy cũ, nên hai máy có tốc độ tương đương cho bài này.
Số 429 và số lần thử bị phí đổi hàng chục lần, lớn hơn nhiều so với chênh lệch giữa hai máy.

## Kết quả

Cột "Sau" của các dòng 3 worker, email lỗi, kill worker và Redis lấy từ các file `sau-*` của PR #111 (có token bucket và circuit breaker).

| Chỉ số | Trước | Sau | Ghi chú |
|---|---|---|---|
| Tin tạo ra từ 4 sự kiện | 11.044 + 1.234 mục bản tin tuần | 11.044 + 1.234 | Số tin khớp với `messages.plan()` trên toàn bộ người nhận ở mọi lần chạy |
| `POST /events` chậm nhất (4 cùng lúc) | 1,52 s | 0,97 s | Chọn trước người nhận trong SQL |
| Nạp 10.000 người (`/subscribers/import`) | 0,72 s | 0,61 s | Không phải điểm nghẽn, giữ nguyên `executemany` |
| Tới tin cuối, 1 worker | 143 s | 142 s | Zalo là kênh chậm nhất: 2.113 tin, 15 tin/giây cho cả hai khoa |
| p95 email: sinh viên có môn bị đổi / người theo dõi ngành | 43 s / 46 s | **24 s / 43 s** | Hàng ưu tiên + relay giữ stream ngắn |
| 3 worker: số lần nền tảng trả 429 | 3.753 | **256** (−93%) | Token bucket chung cho mọi worker của tài khoản |
| 3 worker: lần thử bị phí | 3.646 | **256** (−93%) | Mỗi lần thử bị phí ở đây là một lần 429 |
| 3 worker: tới tin cuối | 140 s | 135 s | Xô theo tài khoản: mỗi khoa 15/giây thay vì chia nhau 15/giây |
| Máy chủ email lỗi 5 phút: tin dead | 0 | **0** | Mọi thư đã tới lần thử 7-8/8: lỗi lâu thêm khoảng 1 phút là thư bắt đầu chết |
| Máy chủ email lỗi 5 phút: lần thử bị phí | 45.689 (≈ 6,6 lần mỗi thư) | **14** email (6.924 lần cho 6.910 thư) | Breaker mở thì không gọi, không tính lần thử |
| Máy chủ email lỗi 5 phút: tới thư cuối | 411 s | 350 s | Breaker thử lại mỗi 30 giây; thư đi hết khoảng 45 giây sau khi máy chủ email nhận lại |
| Kill worker email: mất / trùng | 0 / 0 | 0 / 0 | Worker bật lại lấy lại tin chưa ACK (XAUTOCLAIM) |
| Khởi động lại Redis: mất / trùng | 0 / 1 | 0 / 4 | Không mất tin; trùng nằm trong cam kết "ít nhất một lần" (ADR 0006), 1 email, 1 Telegram, 1 Zalo, 1 Messenger. Trùng tăng từ 1 lên 4, chưa rõ nguyên nhân, cần đo lại vài lần. `fanout.py` trả mã 1 khi có trùng, nên lần chạy matrix hiện đỏ |
| k6 `/preferences`, `/confirm`: p95 / lỗi | | 3,6 ms / 0% (7.599 yêu cầu) | Ngưỡng: p95 < 500 ms, lỗi < 1% |

## Cách đọc cho báo cáo

- **Trước/sau phải cùng máy, cùng seed, cùng cấu hình** (`compose.load.yaml`). Số tuyệt đối phụ thuộc máy; so sánh
  tương đối mới có ý nghĩa. Workflow **Delivery load** (chạy tay, `scenario = matrix`) chạy đủ các ca trên cùng một
  máy GitHub và ghi bảng vào Summary.
- Máy chủ email "sập" được giả bằng chế độ chaos của Mailpit (trả 451 cho mọi thư), không dừng container (lý do:
  ADR 0017).
- Phần viết bởi ai: kịch bản tải, ưu tiên, chọn trước SQL, chỗ cắm và số liệu "trước" do Claude viết và đo; token
  bucket và circuit breaker cũng do Claude viết (2026-12-13, theo yêu cầu của SON).
