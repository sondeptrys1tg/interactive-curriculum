# Số liệu thử tải (phần 2)

**Dùng số ở mục "Đo lặp" cho báo cáo.** Bảng "Lần đo đầu" bên dưới chỉ có một lượt cho mỗi ca và đo "trước", "sau"
trên hai máy khác nhau, giữ lại để đối chiếu.

## Đo lặp: 3 lượt cho mỗi cấu hình (2027-01-02)

Mỗi lượt là một máy GitHub riêng, chạy lần lượt cả 3 cấu hình × 7 ca trên chính máy đó, thứ tự cấu hình xoay vòng giữa
các lượt. Cùng 10.000 người nhận (cố định seed), nên khác biệt giữa các lượt là do máy và thời điểm, không do dữ liệu.

| Cấu hình | Code |
|---|---|
| `truoc` | `app/` ở f5644e6: chưa có ưu tiên, token bucket, circuit breaker |
| `mac-dinh` | `app/` hiện tại, công tắc phần B để mặc định |
| `thich-nghi` | như trên, bật `RATE_MODE=aimd BREAKER_MODE=window RELAY_AGING_SECONDS=260 BACKOFF_JITTER=full` |

Bảng chính, trung vị (nhỏ nhất - lớn nhất) của 3 lượt. Đủ mọi chỉ số: `lap-lai-2027-01-02.md`; từng lượt:
`lap-lai-2027-01-02.json`.

| Ca, chỉ số | `truoc` | `mac-dinh` | `thich-nghi` |
|---|---|---|---|
| 1 worker: số lần 429 | 0 | 281 (279 - 413) | 325 (255 - 344) |
| 1 worker: tới tin cuối (s) | 141,8 (141,6 - 142,8) | 140,0 (136,5 - 140,5) | 152,6 (147,1 - 154,4) |
| 1 worker: p95 email trực tiếp (s) | 26,9 (20,7 - 31,5) | 19,3 (13,1 - 19,7) | 15,2 (11,9 - 19,4) |
| 3 worker: số lần 429 | 3.504 (3.351 - 3.846) | 275 (272 - 366) | 171 (165 - 209) |
| 3 worker: tới tin cuối (s) | 142,6 (117,1 - 145,2) | 134,1 (128,5 - 135,6) | 127,4 (125,4 - 128,0) |
| Email lỗi 5 phút: lần thử email bị phí | 44.856 (44.849 - 45.563) | 14 (12 - 14) | 19 |
| Email lỗi 5 phút: tin dead | 0, 0 và 1.442 | 0 | 0 |
| Email lỗi xen kẽ 50%: lần thử email bị phí | 6.067 (6.061 - 6.292) | 197 (63 - 355) | 48 (39 - 80) |
| Email lỗi xen kẽ 50%: tin dead | 23 (8 - 25) | 0 | 0 |
| Email lỗi xen kẽ 50%: p95 email trực tiếp (s) | 61,9 (59,2 - 68,2) | 345,6 (343,0 - 348,3) | 344,0 (343,0 - 345,1) |
| Hạ giới hạn còn 1/2: số lần 429 | 563 (560 - 575) | 1.108 (982 - 1.373) | 451 (427 - 502) |
| Hạ giới hạn còn 1/2: tới tin cuối (s) | 345,1 (341,9 - 353,3) | 185,3 (179,2 - 197,1) | 275,9 (269,5 - 288,9) |
| Khởi động lại Redis: trùng ở từng lượt | 1, 0, 0 | 0, 0, 0 | 0, 2, 0 |
| Kill worker email: trùng ở từng lượt | 0, 0, 1 | 0, 0, 1 | 0, 0, 0 |
| Tin mất, mọi ca | 0 | 0 | 0 |

Đọc bảng:

- **Chắc (khoảng của 3 lượt không chồng nhau):** với 3 worker, token bucket giảm số lần 429 khoảng 92%; khi email lỗi
  5 phút, breaker giảm lần thử bị phí từ khoảng 45.000 xuống 14. Khi nền tảng hạ giới hạn, `thich-nghi` giảm 429
  khoảng 59% so với `mac-dinh`, nhưng tới tin cuối lâu hơn khoảng 49%.
- **Code cũ có làm chết tin.** Lần đo đầu ghi 0 dead khi email lỗi 5 phút; đo lặp thì một trong ba lượt có 1.442 thư
  dead. Khi email lỗi xen kẽ, cả ba lượt đều có dead. Code hiện tại: 0 ở mọi lượt.
- **Token bucket làm ca 1 worker tệ hơn về 429** (0 thành 281), dù không mất tin và tới tin cuối không chậm đi. Khả
  năng cao là do cho gửi dồn: `RATE_BURST` mặc định bằng tốc độ, nên trong một giây xô có thể cho qua tới 2 × tốc độ
  (Telegram 50, giới hạn 30). Chưa thử xác nhận; cách thử: đặt `RATE_BURST` sao cho tốc độ + burst không quá giới hạn.
- **Breaker làm email chậm hơn nhiều khi lỗi chỉ xen kẽ** (p95 từ 62 s lên 345 s): breaker mở thì cả những thư lẽ ra
  gửi được cũng phải chờ, gần như tới khi máy chủ email hết lỗi. Đổi lại là 0 dead và ít lần thử bị phí.
- **Trùng khi khởi động lại Redis** xuất hiện rải rác (0 đến 2) ở cả code cũ lẫn mới. Con số 4 của lần đo đầu không
  lặp lại; 3 lượt chưa đủ để nói bản nào trùng nhiều hơn, và nguyên nhân vẫn chưa rõ.
- Ba lượt chỉ cho biết độ dao động, không phải khoảng tin cậy. Chỗ hai khoảng chồng nhau thì không nên kết luận.

Chạy lại: workflow **Delivery load**, `scenario = repeat` (khoảng 90 phút), hoặc trên máy có Docker, trong
`services/delivery`: `bash tests/load/repeat.sh <thư mục> truoc mac-dinh thich-nghi` (kịch bản xóa volume của stack thử
và tạm đổi `app/` sang code cũ, nên commit mọi thay đổi trước).

## Lần đo đầu (một lượt mỗi ca, 2026-12-05 và 2026-12-13)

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

### Kết quả của lần đo đầu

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
| Máy chủ email lỗi 5 phút: tin dead | 0 | **0** | Đo lặp: code cũ có lượt 1.442 dead, xem trên. Mọi thư đã tới lần thử 7-8/8: lỗi lâu thêm khoảng 1 phút là thư bắt đầu chết |
| Máy chủ email lỗi 5 phút: lần thử bị phí | 45.689 (≈ 6,6 lần mỗi thư) | **14** email (6.924 lần cho 6.910 thư) | Breaker mở thì không gọi, không tính lần thử |
| Máy chủ email lỗi 5 phút: tới thư cuối | 411 s | 350 s | Breaker thử lại mỗi 30 giây; thư đi hết khoảng 45 giây sau khi máy chủ email nhận lại |
| Kill worker email: mất / trùng | 0 / 0 | 0 / 0 | Worker bật lại lấy lại tin chưa ACK (XAUTOCLAIM) |
| Khởi động lại Redis: mất / trùng | 0 / 1 | 0 / 4 | Không mất tin; trùng nằm trong cam kết "ít nhất một lần" (ADR 0006), 1 email, 1 Telegram, 1 Zalo, 1 Messenger. Đo lặp: 0 đến 2, xem trên. `fanout.py` trả mã 1 khi có trùng, nên lần chạy matrix có thể đỏ |
| k6 `/preferences`, `/confirm`: p95 / lỗi | | 3,6 ms / 0% (7.599 yêu cầu) | Ngưỡng: p95 < 500 ms, lỗi < 1% |

## Cách đọc cho báo cáo

- **Trước/sau phải cùng máy, cùng seed, cùng cấu hình** (`compose.load.yaml`). Số tuyệt đối phụ thuộc máy; so sánh
  tương đối mới có ý nghĩa. Workflow **Delivery load** (chạy tay, `scenario = matrix`) chạy đủ các ca trên cùng một
  máy GitHub và ghi bảng vào Summary.
- Máy chủ email "sập" được giả bằng chế độ chaos của Mailpit (trả 451 cho mọi thư), không dừng container (lý do:
  ADR 0017).
- Phần viết bởi ai: kịch bản tải, ưu tiên, chọn trước SQL, chỗ cắm và số liệu "trước" do Claude viết và đo; token
  bucket và circuit breaker cũng do Claude viết (2026-12-13, theo yêu cầu của SON).

## Phần B: gửi tự điều chỉnh (SON viết, khung dựng ngày 2026-12-22)

Câu hỏi (RQ2): khi không biết đúng giới hạn của nền tảng, hoặc kênh lỗi xen kẽ, hệ thống có tự thích nghi mà không
mất tin, không làm đói tin ưu tiên thấp? Công thức và nguồn (Chiu và Jain 1989; Shreedhar và Varghese 1996; Google
SRE ch. 21; Brooker 2015; Little 1961): tài liệu "Thuật toán của hệ thống: hiện trạng và hướng cải thiện", mục
"Công thức cho B".

| Công tắc (mặc định = như trước) | Phần SON viết trong `app/adaptive.py` | Chỗ đã cắm sẵn |
|---|---|---|
| `RATE_MODE=aimd` (`fixed`) | `AdaptiveRate`: giảm nhân khi có 429, tăng cộng khi ổn, theo từng khoảng | `guards.Guards`: đặt `rate` của token bucket trước mỗi lần lấy token; worker báo 429 và gửi được qua `guards.report` |
| `BREAKER_MODE=window` (`consecutive`) | `WindowBreaker`: mở theo tỉ lệ lỗi trong N lần gần nhất | `guards.make_breaker` |
| `RELAY_AGING_SECONDS=60` (`0`) | `effective_priority`: max(0, p − ⌊chờ/τ⌋) | `relay.PICK_AGED` (SQL cùng công thức) và `relay.rank`; `tests/test_adaptive.py` kiểm SQL và Python cho cùng thứ tự |
| `BACKOFF_JITTER=full` (`equal`) | `full_jitter`: U(0, min(cap, base·2^n)) | `worker.backoff` |

Tham số thêm: `AIMD_MIN_RATE`, `AIMD_MAX_RATE` (0 = 2 × `RATE_PER_SEC`), `AIMD_ALPHA`, `AIMD_BETA`,
`AIMD_INTERVAL_SECONDS`, `BREAKER_WINDOW`, `BREAKER_MIN_CALLS`, `BREAKER_FAILURE_RATIO` (`app/config.py`). Bật công
tắc mà phần tương ứng chưa có code thì worker hoặc relay dừng ngay lúc khởi động và báo rõ.

Các bước:

1. Viết từng phần, chạy `pytest -q -rs tests/test_adaptive.py`: phần chưa có code thì test bị bỏ qua.
2. Đo "trước": workflow **Delivery load**, `scenario = matrix`, để mặc định mọi công tắc. Matrix có thêm hai ca:
   `limit-drop` (lúc đã gửi 30%, nền tảng giả hạ giới hạn mọi kênh chat còn một nửa: tốc độ cấu hình sẵn thành quá
   cao) và `smtp-flaky` (máy chủ email trả 451 cho 50% số thư trong 5 phút).
3. Đo "sau": chạy lại matrix với công tắc đã bật (chọn ở ô nhập của workflow), trên cùng loại máy.
4. So: số 429, lần thử bị phí, p95 theo loại người nhận, thời gian tới tin cuối, mất/trùng. Nên đo thêm thời gian chờ
   lâu nhất của tin ưu tiên 3 và chỉ số Jain giữa hai khoa (công thức trong tài liệu): `fanout.py` chưa tính hai số
   này, SON thêm vào hàm đo.

Đã thử trên máy (1.000 người, chưa bật công tắc nào): `limit-drop` cho 144 lần 429 (zalo 115), 0 mất, 0 trùng;
`smtp-flaky` 30 giây cho 25 lần thử email bị phí, email tới thư cuối sau 49,8 s, 0 mất, 0 trùng.
