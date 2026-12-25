# Phần S: tăng cường bảo mật (khung sườn, SON viết phần lõi)

Rà soát ngày 24/12 (tài liệu "Thuật toán của hệ thống: hiện trạng và hướng cải thiện", mục "Bảo mật") tìm ra 4 lỗ hổng
đăng nhập (đã vá ở PR #133) và 3 chỗ nên nâng cấp thuật toán. Ba chỗ đó là phần S. Claude dựng khung, SON viết 5 hàm
đánh dấu `SON VIẾT`. Mọi công tắc mặc định tắt, nên chưa viết xong thì hệ thống chạy y như trước.

| # | Nâng cấp | SON viết | Công tắc | Đặc tả |
|---|---|---|---|---|
| S1 | Chữ ký sự kiện có thời điểm: `HMAC(K, t "." body)`, nhận khi `\|now − t\| ≤ 300 s`, nhận 2 khóa khi đổi khóa | `sign_v2`, `verify_v2` trong `services/delivery/app/hardening.py` | `SIGNATURE_MODE=v1\|both\|v2`, `SIGNATURE_TOLERANCE_SECONDS`, `DELIVERY_SECRET_PREVIOUS` | `services/delivery/tests/test_hardening.py` |
| S2 | Bí mật kênh mã hóa AES-256-GCM có AAD = khoa và kênh: chép bản mã sang dòng khác không mở được | `aead_seal`, `aead_open` trong `services/delivery/app/hardening.py` | `CHANNEL_SECRET_AEAD_KEY` | như trên |
| S3 | Giới hạn tần suất bằng bộ đếm cửa sổ trượt: `ước = c_trước·(W − e)/W + c_nay`, 3 số mỗi khóa thay vì mọi mốc thời gian | `WindowCounter.allow` trong `services/portal/app/ratelimit.py` | `PORTAL_RATELIMIT_MODE=log\|counter` | `services/portal/tests/test_ratelimit_counter.py` |

Phần Claude đã viết (không cần sửa): chọn cách kiểm chữ ký theo `SIGNATURE_MODE` (`check_signature`), `send_event.py`
gửi thêm header `X-Signature-Timestamped`, `Box` trong `app/crypto.py` gọi `aead_seal`/`aead_open` và vẫn đọc được bản
Fernet cũ, 4 chỗ mở/khóa bí mật truyền `aad_for(khoa, kênh)`, cổng web tạo bộ giới hạn qua `ratelimit.make`, và
`check_config`: bật công tắc mà hàm chưa có code thì dịch vụ dừng ngay lúc khởi động và báo rõ.

## Làm theo thứ tự

1. Viết một hàm, chạy test của nó. Test của hàm chưa có code được bỏ qua (`-rs` liệt kê lý do):

       cd services/delivery && pytest -q -rs tests/test_hardening.py
       cd services/portal && pytest -q -rs tests/test_ratelimit_counter.py

2. Đo trước/sau. Hai lệnh dưới đây chạy ngay; cột "sau" ghi "chưa có code" cho tới khi SON viết xong:

       cd services/delivery && python experiments/security/measure.py --out experiments/security/ket-qua.md
       cd services/portal && python experiments/ratelimit_bench.py --out experiments/ratelimit-ket-qua.md

3. Bật công tắc khi chạy stack (`compose.yaml`) và kiểm lại: `SIGNATURE_MODE=both` trước (CI cũ vẫn gửi được), rồi
   `v2` sau khi publish đã gửi header mới (đặt `SIGNATURE_MODE` trong secret/biến của workflow publish).

## Số đo mong đợi (để biết code đúng hướng, không phải kết quả để ghi báo cáo)

Claude đã thử đặc tả bằng một bản cài tạm (không commit) để chắc test và công cụ đo tự nhất quán. Bản đó cho:

- S1: gửi lại sau 301 giây, 1 giờ, 1 ngày, 30 ngày: v1 nhận hết, v2 từ chối hết. Kiểm chữ ký 1,2 → 2,7 µs.
- S2: chép bản mã sang khoa khác hoặc kênh khác: Fernet mở được, AEAD bị chặn. Lật 1 bit: cả hai chặn 100%.
- S3: 10.000 khóa × 120 lời gọi: 47,6 MB → 1,5 MB. Nhiều nhất trong 60 giây bất kỳ với limit 120: tải đều 120, dồn ở
  ranh giới 122 (+2%), Poisson 126 (+5%), so với log luôn đúng 120.

Số ghi vào báo cáo là số SON chạy trên code của mình.
