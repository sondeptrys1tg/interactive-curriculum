# Dịch vụ gửi thông báo (Delivery Service)

Trước đây `curriculum/tools/notify.py` gửi email, Telegram và Teams ngay trong job publish trên GitHub Actions (nay vẫn là đường dự phòng). Cách này đủ dùng cho vài người nhận, nhưng có bốn điểm yếu:

- Gửi lỗi giữa chừng thì không biết ai đã nhận, ai chưa.
- Chạy lại workflow thì gửi lại cho tất cả.
- Không có nhật ký gửi.
- Danh sách người nhận nằm trong `subscribers.yaml` ở repo, và người nhận không tự hủy được.

Dịch vụ này tách phần gửi ra một backend riêng. CI chỉ báo "đã phát hành cs-2026.5", còn dịch vụ lo việc gửi cho tới khi xong.

```
CI publish ──(CloudEvent ký HMAC)──► API ──► Postgres: events, deliveries (outbox), subscribers
                                                   │
                                     relay ◄───────┘  tin tới hạn → Redis Streams, mỗi kênh một stream
                                       │
                ┌──────────────────────┼──────────────────────┐
   worker-email  worker-telegram  worker-teams  worker-discord  worker-zalo  worker-messenger
   (SMTP)        (Bot API)        (webhook)     (webhook)       (OA API)     (Send API)
        │   mỗi tin dùng tài khoản kênh của KHOA phát hành (channel_accounts, mã hóa), không có thì tài khoản chung
        └───────── kết quả ghi lại Postgres: sent, thử lại sau, chờ khoa sửa token, hoặc dead ─┘

           digest: gom tin của người chọn "mỗi tuần một lần" thành một bản tin

           campaign: tới giờ thì đăng từng bài của chiến dịch nội dung (ADR 0023)

           sync: đưa LMS về đúng phiên bản mới nhất, kiểm tra Pages (xem "Đồng bộ hệ thống đích")
```

## Đảm bảo gì

| Tình huống | Cách xử lý | Kiểm chứng trong `tests/e2e.py` |
|---|---|---|
| CI gửi lại cùng sự kiện (chạy lại workflow) | Sự kiện có `id` (mặc định là tag). Trùng `id` thì trả `duplicate`, không tạo tin mới | Có |
| Cùng tag nhưng `id` khác | Mỗi tin có `idem_key = <tag>\|<kênh>\|<người nhận>` là khóa UNIQUE, nên không tạo tin trùng | Có: 0 tin mới |
| Kênh lỗi tạm thời (500, 429, mất mạng) | Thử lại với backoff mũ có jitter. Với 429 thì chờ đúng `retry_after` của Telegram. Tối đa `MAX_ATTEMPTS` lần | Có: 3 lỗi 500 → vẫn gửi đủ |
| Lỗi vĩnh viễn (chat_id sai, email bị từ chối) | Chuyển `dead` ngay, ghi lý do. Quản trị có thể gửi lại bằng `POST /events/{id}/retry` | Có |
| Worker chết giữa chừng | Tin chưa ACK nằm trong pending list của Redis. Worker khởi động lại lấy lại bằng `XAUTOCLAIM` | Có: SIGKILL worker email, 0 tin mất |
| Hai worker cùng lấy một tin | Khóa dòng `FOR UPDATE SKIP LOCKED` trong lúc gửi. Tin đã `sent` thì bỏ qua | Có: 0 thư trùng |
| Redis mất dữ liệu, relay chết | Postgres là nguồn sự thật. Tin nằm ở `queued` quá `QUEUED_TIMEOUT_SECONDS` được đẩy lại | Đọc code `app/relay.py` |
| Người nhận không muốn nhận | Mỗi email có link chọn kênh và link hủy. Token riêng cho từng người. Email có `List-Unsubscribe` (RFC 8058): nút "Hủy đăng ký" của Gmail/Outlook gọi `POST /unsubscribe` | Có (`distribution_e2e.py`) |
| Ai đó đăng ký bằng email người khác | Chưa bấm nút xác nhận thì không nhận gì. Email đã có thì không đổi lựa chọn, chỉ gửi lại thư; tối đa một thư mỗi `CONFIRM_COOLDOWN_SECONDS` | Có (`distribution_e2e.py`) |
| Trình quét link của hộp thư mở link xác nhận | Link chỉ mở trang có nút; xác nhận bằng POST | Có (`distribution_e2e.py`) |
| Token kênh của khoa bị thu hồi, hết hạn | Tài khoản khoa chuyển `failing`, tin chờ (không tăng số lần thử, không `dead`). Khoa dán token mới thì tin đi ngay. Zalo có refresh token thì tự gia hạn | Có (`distribution_e2e.py`) |

Đây là đảm bảo **ít nhất một lần** (at-least-once). Nếu worker chết đúng sau khi SMTP nhận thư mà chưa kịp ghi `sent`, thư đó có thể được gửi lần hai. Hai bản có cùng `Message-ID`, nên hộp thư thường gộp lại. Trong các lần chạy thử, số thư trùng là 0.

## Chạy thử ở máy (không cần tài khoản thật)

Cần Docker và Python 3.12. Chạy từ thư mục `services/delivery`:

```bash
docker compose -f compose.yaml -f compose.test.yaml up -d --build --wait
pip install -r requirements-dev.txt
pytest -q                 # test đơn vị
python tests/e2e.py       # kịch bản gửi tin đầy đủ, khoảng 15 giây
python tests/campaign_e2e.py  # chiến dịch nội dung: duyệt, đăng đúng giờ, hủy, không trùng, khoảng 25 giây
python tests/sync_e2e.py  # kịch bản đồng bộ: LMS sập lúc phát hành rồi tự hồi phục, khoảng 30 giây
```

Bản test thay kênh thật bằng hai dịch vụ giả:

- Email vào **Mailpit**. Xem các thư ở http://localhost:8025.
- Telegram và Teams vào `tests/mock_chat.py`, có thể bật lỗi theo ý muốn.
- LMS và trang Pages giả là `tests/mock_lms.py` (cổng 9100), có công tắc sập và lệnh giả sửa tay.

Sau khi chạy có thể xem thêm:

- http://localhost:8080/docs: tài liệu API (OpenAPI).
- http://localhost:8080/metrics: số liệu cho Prometheus.

Tắt và xóa dữ liệu: `docker compose -f compose.yaml -f compose.test.yaml down -v`

Kết quả một lần chạy ở máy (CI ghi kết quả của mỗi lần vào Summary của job `delivery`):

| Chỉ số | Giá trị |
|---|---|
| Đợt phát hành cs-2026.2 với 334 người nhận giả lập | 205 tin (200 email, 4 Telegram, 1 Teams), 208 lần thử, xong trong 3,6 giây |
| Kill worker email sau khi gửi khoảng 40/200 thư | 0 thư mất, 0 thư trùng, gửi xong khoảng 4,5 giây sau khi kill |
| Độ trễ email p50 / p95 (worker giới hạn 80 thư/giây) | 2,8 giây / 5,5 giây |
| LMS sập lúc phát hành `ds-2026.31` (`tests/sync_e2e.py`, bản test kiểm tra lại mỗi 3 giây) | Thông báo vẫn gửi xong; LMS bị thử 4 lần trong lúc sập; khớp 3 giây sau khi sống lại, đẩy đúng 1 lần; sửa tay LMS bị phát hiện và sửa lại sau 3,5 giây |

## API

| Đường dẫn | Ai gọi | Việc làm |
|---|---|---|
| `POST /events` | CI publish | Nhận sự kiện CloudEvents 1.0, type `org.interactive-curriculum.release.published`. Header `X-Signature-256: sha256=<HMAC của body bằng DELIVERY_SECRET>`. Trả về 202 kèm số tin đã tạo |
| `GET /events/{id}` | Quản trị | Số tin theo kênh và trạng thái, `done` khi mọi tin đã `sent` hoặc `dead` |
| `POST /events/{id}/retry` | Quản trị | Gửi lại các tin `dead` |
| `GET /deliveries?event=&status=` | Quản trị | Danh sách tin. Địa chỉ được che (`s***@gmail.com`) |
| `POST /subscribers/import` | Quản trị | Nạp người nhận, cùng dạng `subscribers.yaml`. Giữ nguyên lựa chọn kênh và trạng thái hủy của người cũ |
| `GET/POST /subscribe` | Ai cũng vào được | Tự đăng ký bằng email: loại (sinh viên, giảng viên, người theo dõi), ngành, môn, khi nào nhận, tần suất. Gửi thư xác nhận qua outbox |
| `GET/POST /confirm?token=` | Người nhận | GET hiện nút, POST xác nhận |
| `GET/POST /preferences?token=` | Người nhận | Trang tự chọn kênh (email, Telegram, Zalo, Messenger: chỉ kênh người đó có địa chỉ và khoa đã kết nối), chủ đề, tần suất |
| `GET /unsubscribe?token=` | Người nhận | Hủy nhận tin. `POST` là hủy một chạm (RFC 8058) |
| `POST /digest/run` | Quản trị | Gom bản tin tuần ngay, không chờ lịch |
| `POST /campaigns` | Cổng web | Tạo chiến dịch nội dung (bản nháp): ngành, người nhận (`group`, `followers`), các bài với giờ đăng. Xem [ADR 0023](../../docs/adr/0023-chien-dich-noi-dung.md) |
| `GET /campaigns?faculty=`, `GET /campaigns/{id}` | Cổng web | Danh sách; chi tiết từng bài và số tin đã gửi/lỗi |
| `POST /campaigns/{id}/approve`, `/cancel` | Cổng web | Duyệt (người duyệt khác người tạo); hủy các bài chưa đăng |
| `POST /campaigns/run` | Quản trị | Đăng ngay các bài đã tới giờ, không chờ lịch |
| `PUT /faculties/{khoa}/programs` | Cổng web | Ngành nào thuộc khoa nào (để chọn tài khoản kênh) |
| `GET /faculties/{khoa}/channels` | Cổng web | Tài khoản kênh của khoa: trạng thái, bản che, trường cần nhập, nhật ký |
| `PUT/DELETE /faculties/{khoa}/channels/{kênh}` | Cổng web | Kết nối, thay, ngắt tài khoản kênh của khoa. Kiểm tra cấu hình, mã hóa, ghi nhật ký, đưa lại tin đang chờ |
| `POST /faculties/{khoa}/channels/{kênh}/test` | Cổng web | Gửi thử một tin bằng tài khoản của khoa, cập nhật trạng thái |
| `GET /releases?programs=cs,ce&limit=` | Cổng web | Mỗi bản phát hành đã tới kênh nào, hệ thống đích nào: số tin đã gửi/đang chờ/lỗi, tin đầu và tin cuối, lúc đích khớp lần đầu. Chỉ số đếm, không có người nhận. Trang **Trạng thái phát hành** của cổng web đọc từ đây |
| `GET /sync?program=&target=` | Quản trị | Trạng thái đồng bộ của từng (đích, ngành): phiên bản mong muốn, đích đang có, số lần thử, lỗi gần nhất, thời gian hội tụ |
| `GET /sync/log?program=` | Quản trị | Nhật ký đồng bộ: nhận phiên bản, lỗi, đẩy, khớp, phát hiện lệch, bỏ qua sự kiện cũ |
| `POST /sync/reconcile?program=&target=` | Quản trị | Đối soát ngay, không chờ lịch |
| `GET /healthz`, `GET /metrics` | Giám sát | Kiểm tra sống, số liệu Prometheus (có `delivery_sync_targets`, `delivery_sync_drift`, `delivery_sync_lag_seconds`) |

API quản trị cần header `Authorization: Bearer <ADMIN_TOKEN>`. Nếu chưa đặt `ADMIN_TOKEN` thì các API này tắt (trả 403).

`send_event.py` là công cụ dòng lệnh chỉ dùng thư viện chuẩn. CI sẽ dùng nó để gửi sự kiện:

```bash
DELIVERY_SECRET=... python send_event.py event --url https://<dịch vụ>/events --program cs --version 2026.5 \
    --changes changes.json --report compare.json --site-url ... --article-url ...
ADMIN_TOKEN=... python send_event.py import --url https://<dịch vụ>/subscribers/import ../../curriculum/subscribers.yaml
```

Mã thoát là 0 khi dịch vụ nhận sự kiện, 2 khi không nhận. Mã 2 cho phép workflow publish chuyển sang gửi trực tiếp như hiện nay.

## Đồng bộ hệ thống đích (LMS, Pages)

Thông báo là việc gửi **một lần**. Còn LMS (Moodle, hệ thống đăng ký môn...) phải **luôn** có phiên bản mới nhất của mỗi ngành, kể cả khi nó sập đúng lúc phát hành, hoặc có người sửa tay sau đó. Worker `sync` (`app/sync.py`) lo việc này theo kiểu đối soát (reconciliation), giống cách Kubernetes hay Terraform đưa hệ thống về trạng thái mong muốn ([ADR 0012](../../docs/adr/0012-dong-bo-va-doi-soat.md)):

```
POST /events ──► sync_targets: (lms, cs) mong muốn 2026.7      cùng giao dịch với outbox
                               (pages, cs) mong muốn 2026.7
worker sync, lặp lại:  hỏi đích đang có bản nào ─► khớp: in_sync, kiểm tra lại sau SYNC_RECHECK_SECONDS
                                                  ├► lệch: đẩy bản mong muốn rồi hỏi lại (đích push)
                                                  ├► lệch: chỉ báo waiting (đích observe, như Pages)
                                                  └► lỗi: failing, thử lại theo backoff, không bỏ cuộc
```

| Tình huống | Cách xử lý | Kiểm chứng trong `tests/sync_e2e.py` |
|---|---|---|
| LMS sập đúng lúc phát hành | Publish và thông báo vẫn chạy, không rollback. LMS ở `failing`, thử lại theo backoff mũ (thưa nhất `SYNC_BACKOFF_MAX_SECONDS`) | Có: thông báo gửi xong, LMS thử lại nhiều lần |
| LMS sống lại | Lần thử kế tiếp đẩy bản mong muốn, LMS về `in_sync`, ghi `synced_at` | Có: khớp sau khoảng 3 giây, đẩy đúng 1 lần |
| Có người sửa tay LMS | Lần kiểm tra định kỳ thấy lệch, đếm `drift_count`, đẩy lại | Có: `drift_count` = 1, LMS trở lại bản đúng |
| Sự kiện cũ tới sau sự kiện mới | So phiên bản, bỏ qua bản cũ hơn, ghi `ignored` vào nhật ký. LMS không bị kéo lùi | Có |
| Pages chưa lên bản mới (hoặc publish đã tự rollback) | Đích `pages` chỉ quan sát: báo `waiting`, không tự sửa vì đẩy Pages là việc của workflow publish | Có |
| Worker sync chết giữa chừng | Dòng được nhận bằng cách dời `next_check_at` (lease 120 giây). Hết lease thì dòng tự tới hạn lại | Đọc code `claim()` |
| Hai worker sync cùng chạy | `FOR UPDATE SKIP LOCKED` khi nhận dòng; kết quả chỉ ghi nếu phiên bản mong muốn chưa đổi | Đọc code `save()` |

LMS thật: đặt `LMS_URL` và `LMS_TOKEN`. Hiện chỉ có một bộ chuyển đổi cho REST API tối thiểu (`GET/PUT /api/programs/<ngành>` có `version`), như `tests/mock_lms.py`. Moodle cần viết thêm một lớp trong `app/targets.py` (web service `core_course_*`). Không có `LMS_URL` thì worker chỉ kiểm tra Pages.

**Circuit breaker.** `app/sync.py` dùng `app/breaker.py` (xem mục "Chịu tải"), mỗi đích một breaker. Giao diện cần có: `CircuitBreaker(failure_threshold, reset_timeout)`, `allow() -> bool`, `record_success()`, `record_failure()`, `state`. Breaker mở thì worker không gọi đích, chỉ ghi `mạch ngắt` vào `last_error` và hẹn lại. Chưa có file thì worker chạy như không có breaker. Ngưỡng đọc từ `BREAKER_FAILURE_THRESHOLD` (5) và `BREAKER_RESET_SECONDS` (30).

## Chọn người nhận

Dịch vụ dùng lại hàm `personal_emails` của `curriculum/tools/notify.py`. Image copy file đó vào khi build, nên logic chọn người nhận chỉ có một bản:

- sinh viên có môn bị đổi (trực tiếp);
- sinh viên có môn bị kéo theo qua chuỗi tiên quyết (gián tiếp);
- giảng viên phụ trách các môn đó.

Khác biệt: dịch vụ lấy danh sách người nhận từ Postgres và tôn trọng lựa chọn của từng người (`app/messages.py`):

- chỉ người `active` và đã xác nhận (`confirmed`); người do quản trị nạp coi như đã xác nhận;
- `mode = all`: nhận mọi lần phát hành của các ngành trong `programs` (sinh viên: cả ngành mình học), kể cả khi không
  có môn nào của mình bị đổi; `mode = affected` (mặc định): như trên, chỉ khi liên quan;
- người theo dõi (`follower`) có danh sách môn được xét như giảng viên: môn bị đổi, bị kéo theo, hoặc đổi đề cương;
- `frequency = weekly`: không tạo tin ngay, ghi một mục vào `digest_items`, tiến trình `digest` gom vào
  `DIGEST_WEEKDAY` lúc `DIGEST_HOUR` (giờ `DIGEST_TZ`, mặc định thứ Hai 8 giờ);
- chỉ tạo tin cho kênh mà khoa của ngành đó có tài khoản (của khoa hoặc chung); thiếu thì đếm vào `unavailable_channels`.

Thiết kế và lý do: [ADR 0016](../../docs/adr/0016-phan-phoi-theo-dang-ky-va-tai-khoan-kenh-cua-khoa.md).

## Tài khoản kênh của từng khoa

Người duyệt của khoa vào cổng web, trang khoa, mục **Kênh thông báo của khoa**, dán token (bot Telegram, webhook
Discord/Teams, Zalo OA, trang Facebook, SMTP), bấm **Gửi thử**. Cổng web gọi API `/faculties/...` ở trên bằng
`DELIVERY_ADMIN_TOKEN`. Dịch vụ:

- kiểm tra cấu hình (trường bắt buộc, cổng SMTP, message tag Messenger; webhook phải là https của Discord hoặc
  Microsoft để không bị lợi dụng gọi vào địa chỉ nội bộ);
- mã hóa bằng Fernet với `CHANNEL_SECRET_KEY` rồi mới ghi DB; chỉ trả bản che (`…abcd`);
- tin của ngành thuộc khoa đi bằng tài khoản của khoa; khoa chưa kết nối thì dùng tài khoản chung nếu có;
- token hỏng: tài khoản `failing`, tin chờ; khoa sửa xong tin đi ngay.

Đổi khóa: đặt `CHANNEL_SECRET_KEY=khóa_mới,khóa_cũ` (khóa đầu để mã hóa, các khóa sau vẫn giải mã được).

## Chịu tải (phần 2)

Mục tiêu: 10.000 người nhận, nhiều khoa phát hành cùng lúc, nền tảng giới hạn tốc độ, máy chủ email có lúc sập.

| Phần | Ở đâu | Ai viết |
|---|---|---|
| Kịch bản tải: 10.000 người cố định seed, 4 ngành phát hành cùng lúc, tiêm lỗi, đo | `tests/load/seed.py`, `tests/load/fanout.py`, `compose.load.yaml` | Claude |
| k6: ~100 yêu cầu/giây vào `/preferences`, `/confirm` | `tests/load/links.js` | Claude |
| Chọn trước người nhận trong SQL (không đọc cả 10.000 người lên Python) | `messages.candidates()`, `POST /events` | Claude |
| Ưu tiên: cột `priority`, relay lấy theo `(priority, id)` và giữ stream ngắn | `app/relay.py`, `schema.sql` | Claude |
| Chỗ cắm token bucket và circuit breaker vào worker | `app/guards.py`, `app/worker.py` | Claude |
| **Token bucket** (Lua + Redis TIME, một xô cho mỗi tài khoản, chung cho mọi worker) | `app/ratelimit.py` | Claude (2026-12-13, theo yêu cầu của SON) |
| **Circuit breaker** (closed / open / half_open, một cái cho mỗi khoa và kênh) | `app/breaker.py` | Claude (2026-12-13, theo yêu cầu của SON) |

Ban đầu SON định tự viết hai lớp này; ngày 2026-12-13 SON đổi ý để hoàn thiện khung dự án trước, nên Claude viết.
Nếu xoá hai file thì dịch vụ vẫn chạy như cũ (chỗ cắm nhập thử). Đặc tả: `tests/test_ratelimit.py` (cần Redis) và
`tests/test_breaker.py`:

```bash
docker compose -f compose.yaml -f compose.test.yaml -f compose.load.yaml up -d --build --wait
REDIS_URL=redis://localhost:6379/0 pytest -q tests/test_ratelimit.py tests/test_breaker.py tests/test_load.py
python tests/load/fanout.py --recipients 10000 --out experiments/sau-1-worker.json
python tests/load/fanout.py --workers 3                        # 3 worker mỗi kênh: có bị 429 không?
python tests/load/fanout.py --workers 1 --fault smtp-down     # máy chủ email sập 5 phút: có tin nào dead không?
docker compose -f compose.yaml -f compose.test.yaml -f compose.load.yaml --profile k6 run --rm k6
```

Worker dùng chúng thế nào:

- Trước khi gửi, `acquire()` trên xô của tài khoản (`ratelimit:<kênh>:<khoa hoặc chung>`, Discord thêm mã ngành vì giới
  hạn theo webhook). Trả số giây > 0 thì worker không ACK, chờ tối đa 1 giây rồi xử lý lại chính tin đó. Redis lỗi
  thì cho gửi (nền tảng trả 429 thì đã có thử lại), không để worker chết.
- Breaker đang mở thì không gọi kênh, hoãn tin `BREAKER_RESET_SECONDS` (cộng jitter) mà **không tăng số lần thử**:
  máy chủ email sập lâu hơn tổng thời gian thử lại (8 lần ≈ 4 phút) thì tin vẫn chờ chứ không thành `dead`.
- Chỉ lỗi tạm thời (`RetryLater`, lỗi lạ) được tính là một lần lỗi của breaker. Lỗi vĩnh viễn (địa chỉ sai, người
  dùng chặn) là lỗi của người nhận, không phải của kênh.

Kết quả đo (trước và sau, 3 lượt mỗi cấu hình) ở `experiments/README.md` và trong Summary của workflow **Delivery load** (chạy tay ở tab Actions).
CI chạy bản 1.000 người nhận ở mỗi PR đụng tới dịch vụ này.

## Cấu hình

Xem `.env.example`. Copy thành `.env` rồi `docker compose up -d --build`. Kênh nào chưa có cấu hình thì tin của kênh đó nằm chờ, không mất.

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `DELIVERY_SECRET` | (trống: từ chối mọi sự kiện) | Khóa HMAC dùng chung với secret của GitHub Actions |
| `SIGNATURE_MODE` | `v1` | Phần S (`app/hardening.py`, SON viết): `v1` chữ ký cũ; `both` nhận header `X-Signature-Timestamped` nếu có, không thì chữ ký cũ; `v2` chỉ nhận chữ ký có thời điểm. Bật mà chưa có code thì dịch vụ không khởi động. `send_event.py` đọc cùng biến để gửi thêm header mới |
| `SIGNATURE_TOLERANCE_SECONDS` | `300` | Phần S: chữ ký có thời điểm lệch giờ quá bấy nhiêu giây thì từ chối (chống gửi lại sự kiện bị bắt) |
| `DELIVERY_SECRET_PREVIOUS` | (trống) | Phần S: khóa HMAC cũ trong lúc đổi khóa, chỉ dùng với `both`/`v2` |
| `ADMIN_TOKEN` | (trống: tắt API quản trị) | Token cho API quản trị |
| `PUBLIC_URL` | `http://localhost:8080` | Dùng để tạo link chọn kênh và link hủy trong email |
| `SMTP_*`, `MAIL_FROM` | | Giống secret của workflow publish |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TEAMS_WEBHOOK_URL` | | Giống secret của workflow publish |
| `DISCORD_WEBHOOK_URL`, `ZALO_ACCESS_TOKEN`, `MESSENGER_PAGE_TOKEN` | (trống) | Tài khoản CHUNG của kênh mới. Thường để trống: khoa tự kết nối tài khoản của mình |
| `CHANNEL_SECRET_KEY` | (trống: khoa chưa kết nối được) | Khóa Fernet mã hóa tài khoản kênh của khoa. Nhiều khóa cách nhau dấu phẩy khi đổi khóa |
| `CHANNEL_SECRET_AEAD_KEY` | (trống: Fernet như cũ) | Phần S: 32 byte base64 urlsafe. Bí mật kênh mới mã hóa AES-256-GCM với AAD = khoa và kênh, nên chép bản mã sang dòng khác không mở được. Bản Fernet cũ vẫn đọc được. Cần `CHANNEL_SECRET_KEY` |
| `SUBSCRIBE_EMAIL_DOMAINS` | (trống: mọi miền) | Chỉ cho tự đăng ký bằng email các miền này |
| `PROGRAMS` | `cs,ce,ne,ds` | Ngành hiện trên trang đăng ký khi chưa có khoa nào được gán ngành |
| `CONFIRM_COOLDOWN_SECONDS` | 600 | Tối đa một thư xác nhận mỗi khoảng này cho một người |
| `DIGEST_WEEKDAY`, `DIGEST_HOUR`, `DIGEST_TZ` | 0, 8, `Asia/Ho_Chi_Minh` | Lịch bản tin tuần (0 = thứ Hai) |
| `MAX_ATTEMPTS` | 8 | Số lần thử tối đa trước khi chuyển `dead` |
| `BACKOFF_BASE_SECONDS`, `BACKOFF_MAX_SECONDS` | 2, 600 | Thời gian chờ giữa các lần thử: base·2^(n−1), tối đa 600 giây |
| `CLAIM_IDLE_MS` | 60000 | Sau bao lâu thì worker khác lấy lại tin của worker đã chết |
| `EMAIL_RATE_PER_SEC`, `TELEGRAM_RATE_PER_SEC` | 0 (không giới hạn), 25 | Giới hạn tốc độ gửi để không bị nhà cung cấp chặn. Có `app/ratelimit.py` thì là tốc độ của MỘT tài khoản, chung cho mọi worker; chưa có thì là của từng worker |
| `RATE_BURST` | (bằng tốc độ) | Số tin được gửi dồn một lúc (sức chứa của xô token) |
| `RELAY_MAX_BACKLOG` | 500 | Relay chỉ đẩy thêm tin vào stream của một kênh khi số tin đang chờ ở đó dưới mức này |
| `BREAKER_FAILURE_THRESHOLD`, `BREAKER_RESET_SECONDS` | 5, 30 | Circuit breaker (khi có `app/breaker.py`): mấy lỗi liên tiếp thì ngắt, ngắt bao lâu thì thử lại |
| `LMS_URL`, `LMS_TOKEN` | (trống: không có đích LMS) | LMS cần đồng bộ |
| `SYNC_PAGES` | 1 | 0 thì không kiểm tra trang Pages |
| `SYNC_RECHECK_SECONDS` | 300 | Đích đã khớp: bao lâu kiểm tra lại một lần (để bắt lệch) |
| `SYNC_BACKOFF_BASE_SECONDS`, `SYNC_BACKOFF_MAX_SECONDS` | 5, 60 | Đích lỗi: thời gian chờ giữa các lần thử, thưa nhất 60 giây |
| `SYNC_TIMEOUT_SECONDS` | 5 | Thời gian chờ mỗi lần gọi đích |

## Bước tiếp theo

1. **(Xong)** Dịch vụ chạy bằng Compose, có test end-to-end trong CI.
2. **(Xong, ADR 0010)** Workflow publish gọi dịch vụ bằng `send_event.py` qua `curriculum/tools/send_notifications.sh` khi có biến `DELIVERY_URL`, rồi `send_event.py wait` chờ gửi xong. Dịch vụ không trả lời thì gửi trực tiếp như cũ. `tests/publish_path.py` kiểm tra cả ba đường trong CI.
3. **(Xong code, ADR 0011)** Chạy trên máy Azure: Terraform tạo máy (`infra/terraform/azure`), Ansible cài và deploy (`infra/ansible`), `compose.prod.yaml` dùng image trên GHCR và Caddy HTTPS, workflow `delivery-deploy.yml` deploy sau mỗi merge và tự quay về image cũ khi bản mới hỏng. Cách tạo tài khoản và máy: [infra/terraform/azure/README.md](../../infra/terraform/azure/README.md).
4. **(PR này, ADR 0012)** Đồng bộ và đối soát LMS, Pages: worker `sync`, bảng `sync_targets` và `sync_log`, `tests/sync_e2e.py`.
5. **(Xong, ADR 0016, code do Claude viết)** Phân phối theo đăng ký: chủ đề, xác nhận hai bước, bản tin tuần, Discord,
   Zalo OA, Messenger, tài khoản kênh của từng khoa. `tests/distribution_e2e.py` trong CI.
6. **(Xong code, ADR 0017, code do Claude viết)** Chịu tải: kịch bản 10.000 người, ưu tiên tin, chỗ cắm, token bucket
   và circuit breaker. Sau đó Prometheus và Grafana đọc `/metrics`.
