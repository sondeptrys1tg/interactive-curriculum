# Cổng web phát hành chương trình (services/portal)

Trang web cho người **không biết code, không có tài khoản GitHub**: thư ký khoa, trưởng bộ môn, trưởng khoa.
Họ đăng nhập bằng email, kéo thả môn giữa các kỳ, sửa đề cương, xem ngay kết quả kiểm tra và tác động,
rồi gửi duyệt. Người duyệt của khoa bấm **Phát hành**. Phía sau, cổng web làm đúng việc một người dùng GitHub
sẽ làm: tạo nhánh, mở Pull Request, đợi `ci-ok`, merge. Sau đó các workflow sẵn có (gắn tag, publish,
thông báo, WordPress, đối soát) chạy như bình thường.

Đây là ý của thầy ở buổi họp 30/11: các bên tự "kéo" hệ thống về để đẩy chương trình của mình, còn DevOps
chỉ quản trị và giám sát. Quyết định và lý do: [ADR 0014](../../docs/adr/0014-cong-web-cho-nguoi-khong-biet-code.md).

## Đường đi của một thay đổi

```
Biên tập viên            Cổng web                                  GitHub (hoặc repo cục bộ)
─────────────            ────────                                  ─────────────────────────
kéo IT013IU sang kỳ 4 ─► áp thử trên bản sao bằng apply_request.py
                         kiểm tra bằng validate.py (lỗi mới + gợi ý)
                         tác động bằng impact.py (môn kéo theo,
                         sinh viên trực tiếp/gián tiếp, giảng viên)
bấm "Gửi duyệt"       ─► tạo nhánh cong-web/<số>, commit, mở PR ─► CI chạy, ra ci-ok
Người duyệt bấm
"Phát hành"           ─► chỉ khi ci-ok xanh: merge PR           ─► curriculum-autotag gắn <ngành>-<version>
                                                                    publish: Pages, PDF, email, Teams...
"Trả lại" / "Rút lại" ─► đóng PR, xóa nhánh, yêu cầu về bản nháp
```

Cổng web không có luật kiểm tra riêng: dùng chính `curriculum/tools` mà CI dùng, nên thứ gì cổng web cho qua
thì CI cũng cho qua, và ngược lại.

## Vai trò

| Vai trò | Làm được |
|---|---|
| Quản trị (email trong `PORTAL_ADMINS`) | Tạo khoa, duyệt khoa tự đăng ký, gán ngành cho khoa, xem nhật ký mọi khoa |
| Người duyệt của khoa (`approver`) | Mọi việc của biên tập viên, duyệt và phát hành yêu cầu của **người khác**, thêm/bớt thành viên khoa mình |
| Biên tập viên của khoa (`editor`) | Đổi kỳ, sửa đề cương, đề xuất phát hành phiên bản mới cho ngành của khoa mình |

- Mỗi khoa chỉ thấy và sửa ngành của mình. Một khoa mới tự đăng ký ở trang **Đăng ký khoa**, quản trị duyệt.
- Duyệt bốn mắt: người tạo yêu cầu không tự phát hành được (bật `PORTAL_ALLOW_SELF_APPROVE=1` chỉ để demo một mình).
- Mọi thao tác ghi vào bảng `audit`, commit có dòng `Requested-by:` và `Portal-request:` để truy ngược.

## Chạy thử trên máy (không cần GitHub, không cần Docker)

```bash
cd services/portal
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
git clone ../.. /tmp/portal-repo                   # một bản clone riêng để cổng web merge vào
PORTAL_REPO=/tmp/portal-repo PORTAL_ADMINS=admin@truong.test PORTAL_DEV_LOGIN=1 PORTAL_ALLOW_SELF_APPROVE=1 \
  uvicorn app.main:get_app --factory --port 8090
```

Mở http://localhost:8090, đăng nhập bằng `admin@truong.test` (link đăng nhập hiện ngay trên trang vì `PORTAL_DEV_LOGIN=1`).
Vào **Quản trị**: tạo khoa, gán ngành `cs`, thêm chính mình làm người duyệt. Sau đó vào ngành CS và kéo thả.
Ở chế độ cục bộ, "CI" là `validate.py` và "merge" là `git merge` vào `main` của bản clone, kèm tag giống `curriculum-autotag.yml`.

Chạy bằng Docker: xem đầu file [compose.yaml](compose.yaml).

Test: `pytest -q` (dựng repo git tạm, đi hết đường: đổi chỗ IT013IU/IT089IU, xem tác động, gửi, tự duyệt bị chặn,
người khác duyệt, merge, tag; thay đổi sai bị chặn kèm gợi ý; sửa đề cương rồi trả lại; khoa này không sửa được ngành khoa kia).

## Chạy thật với GitHub

```
PORTAL_REPO_MODE=github
PORTAL_GITHUB_REPO=sondeptrys1tg/interactive-curriculum
PORTAL_GITHUB_TOKEN=<fine-grained token>
```

Token fine-grained chỉ cho repo này, quyền **Contents: Read and write**, **Pull requests: Read and write**,
**Checks: Read**. Không cần quyền Workflows hay Administration. Nên dùng tài khoản máy (bot) riêng để lịch sử ghi rõ
"cổng web", còn người yêu cầu thật nằm ở dòng `Requested-by:`.

PR do token này mở **có** chạy CI (khác với `GITHUB_TOKEN` của Actions), nên không cần `workflow_dispatch` như bot issue form.
Branch ruleset `ci-ok` vẫn áp dụng: cổng web merge qua API, không vượt qua được check.

## Biến môi trường

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `DATABASE_URL` | `sqlite:///portal.db` | Khoa, thành viên, yêu cầu, nhật ký. Production dùng `postgresql+psycopg://...` |
| `PORTAL_SECRET` | chuỗi thử | Ký cookie phiên. **Bắt buộc** khi chạy thật (`openssl rand -hex 32`): cổng web từ chối khởi động nếu còn giá trị mặc định mà không bật `PORTAL_DEV_LOGIN` |
| `PUBLIC_URL` | `http://localhost:8090` | Dùng trong link đăng nhập gửi qua email |
| `PORTAL_ADMINS` | (trống) | Danh sách email quản trị, cách nhau bằng dấu phẩy |
| `PORTAL_EMAIL_DOMAINS` | (trống = mọi miền) | Chỉ cho đăng nhập bằng email các miền này, ví dụ `hcmiu.edu.vn,hcmut.edu.vn` |
| `PORTAL_DEV_LOGIN` | `0` | `1`: hiện link đăng nhập ngay trên trang thay vì gửi email. Chỉ để thử |
| `PORTAL_ALLOW_SELF_APPROVE` | `0` | `1`: cho người tạo tự phát hành. Chỉ để demo một mình |
| `PORTAL_REPO_MODE` | `local` | `local` hoặc `github` |
| `PORTAL_REPO` | `/data/repo` | Bản clone repo (chế độ github tự clone nếu chưa có) |
| `PORTAL_GITHUB_REPO`, `PORTAL_GITHUB_TOKEN` | | Chế độ github |
| `PORTAL_REQUIRED_CHECK` | `ci-ok` | Check phải xanh mới được merge |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM` | | Gửi link đăng nhập. Dùng chung secret với publish |
| `DELIVERY_URL`, `DELIVERY_ADMIN_TOKEN` | (trống) | Địa chỉ và token quản trị của Delivery Service (`services/delivery`). Có thì trang khoa hiện mục **Kênh thông báo của khoa** cho người duyệt: dán token bot, webhook, Zalo OA, trang Facebook, SMTP của khoa, gửi thử, ngắt. Token được dịch vụ mã hóa, cổng web không lưu |
| `DELIVERY_PUBLIC_URL` | = `DELIVERY_URL` | Địa chỉ Delivery Service mà trình duyệt mở được. Có thì thanh bên có **Đăng ký nhận tin**: trang `/subscribe` của dịch vụ hiện ngay trong cổng web, kèm link và mã nhúng cho website khoa. Đặt riêng khi cổng web gọi dịch vụ bằng tên nội bộ (ví dụ `http://api:8080`) |
| `MOCK_CHAT_URL` | (trống) | Chỉ cho stack thử: máy chủ chat giả `http://localhost:9000`. Có thì quản trị và người duyệt thấy **Tin đã gửi (kênh giả)** và **Thống kê kênh** (tự cập nhật 5 giây) thay vì mở `/admin/messages`, `/admin/stats` và đọc JSON. Để trống khi chạy thật |
| `PORTAL_EMBED_ORIGINS` | (trống) | Các web được nhúng trang `/nhung/...` (lộ trình ngành chỉ đọc, hỏi đáp), cách nhau bằng dấu phẩy, ví dụ `https://scse.hcmiu.edu.vn,https://*.hcmiu.edu.vn`. Trống thì không web nào khác nhúng được. Mọi trang khác của cổng luôn cấm nhúng (chống clickjacking). Đoạn mã để dán: trang **Nhúng vào web khác** (ADR 0018) |
| `PORTAL_ASK_PER_IP_PER_MIN` | `5` | Số câu hỏi mỗi phút cho một IP ở trang hỏi đáp công khai `/nhung/hoi-dap` (IPv6 tính theo dải /64). Vượt thì 429 + `Retry-After`, không gọi AI. `0` = không giới hạn (ADR 0021) |
| `PORTAL_ASK_TOTAL_PER_MIN` | `60` | Trần chung số câu hỏi công khai mỗi phút cho cả cổng, chống nhiều máy cùng lúc tiêu hết ngân sách AI. `0` = không giới hạn |
| `PORTAL_LOGIN_PER_IP_PER_MIN` | `20` | Số lần xin link đăng nhập (`POST /dang-nhap`, mỗi lần một email) mỗi phút cho một IP. Vượt thì 429 + `Retry-After`, không tạo token, không gửi email. `0` = không giới hạn |
| `PORTAL_LOGIN_PER_EMAIL` | `5` | Số link đăng nhập tối đa cho một địa chỉ email trong 15 phút, dù xin từ IP nào (chống dùng cổng spam hộp thư người khác). `0` = không giới hạn |
| `PORTAL_RATELIMIT_MODE` | `log` | Phần S (`app/ratelimit.py`, SON viết `WindowCounter.allow`): `log` giữ mọi mốc thời gian như cũ; `counter` bộ đếm cửa sổ trượt, 3 số mỗi khóa. Áp cho Release API, đăng nhập, hỏi đáp. Đo: `python experiments/ratelimit_bench.py` |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | (của uvicorn) Đứng sau proxy ở máy khác thì đặt IP của proxy, để cổng đọc IP thật của người hỏi từ `X-Forwarded-For` |
| `RELEASE_API_TOKEN` | (trống) | **Chỉ khi thử** (`PORTAL_DEV_LOGIN=1`): bí mật chung đủ quyền mọi khoa để gọi Release API. Chạy thật cổng không nhận token này; mỗi bên tích hợp dùng khóa riêng (mục dưới, ADR 0020) |
| `AI_URL` | (trống) | Địa chỉ dịch vụ AI (`services/ai`). Có thì hiện nút "Xem thông báo mẫu sẽ gửi" ở mỗi yêu cầu và trang **Hỏi đáp**. Trống hoặc dịch vụ lỗi thì cổng web vẫn chạy, chỉ thiếu hai phần đó |

Các địa chỉ dịch vụ (`DELIVERY_URL`, `AI_URL`, `MOCK_CHAT_URL`) gõ thiếu `http://` vẫn được, cổng web tự thêm. Địa chỉ
`localhost`/`127.0.0.1` không đi qua `HTTP_PROXY` của máy. Trang **Quản trị nền tảng** có mục **Kết nối dịch vụ** cho
biết từng dịch vụ có trả lời ở địa chỉ đã đặt không; khi gọi lỗi, câu báo ghi rõ địa chỉ và lý do (dịch vụ chưa chạy,
sai cổng, bị proxy chặn, vừa khởi động lại).

## Release API cho web của nhóm (`/v1`)

Giao diện kéo thả là việc của web nhóm; cổng web lo phần phát hành phía sau (ADR 0019). Mỗi bên tích hợp (web nhóm,
cổng thông tin trường, web của một khoa) có **khóa riêng** (ADR 0020): quản trị cấp ở trang **Quản trị nền tảng**, mục
**Bên tích hợp Release API**, hoặc bằng lệnh:

```bash
python -m app.apikeys create --name web-nhom --faculty cse        # in khóa icp_<id>.<bí mật> MỘT lần
python -m app.apikeys list                                         # không hiện bí mật
python -m app.apikeys revoke <id>                                  # bị từ chối (401) ngay lời gọi sau
# trong stack một lệnh: docker compose exec portal python -m app.apikeys ...
```

Khóa chỉ dùng được với các khoa ghi trên khóa: quyền = vai trò của `X-User-Email` ở từng khoa, giao với phạm vi khóa.
Mỗi khóa có giới hạn lời gọi mỗi phút (mặc định 120; vượt thì 429 + `Retry-After`); nhật ký ghi "người qua bên nào".
Xoay khóa: tạo khóa mới cho cùng bên, bên đó đổi sang, thu hồi khóa cũ. Bên đó gọi từ **máy chủ** của họ:

```bash
curl -s http://localhost:8090/v1/changes/preview \
  -H "Authorization: Bearer $KHOA_CUA_BEN_DO" -H "X-User-Email: thuky@truong.test" \
  -H "Content-Type: application/json" \
  -d '{"program":"cs","changes":[{"type":"move","course":"IT013IU","term":3,"swap":"IT089IU"}]}'
```

| Việc trên web | Gọi |
|---|---|
| Vẽ bảng các kỳ | `GET /v1/programs`, `GET /v1/programs/{program}` |
| Mỗi lần thả một môn | `POST /v1/changes/preview` → `ok`, lỗi kèm gợi ý, rủi ro, số người bị ảnh hưởng, bảng sau khi đổi |
| Bấm "Gửi duyệt" | `POST /v1/requests` → 201 (mở PR, CI chạy); 422 kèm kết quả xem trước nếu còn lỗi |
| Theo dõi | `GET /v1/requests`, `GET /v1/requests/{id}` (CI xanh chưa, lịch sử) |
| Người duyệt bấm | `POST /v1/requests/{id}/approve` (bốn mắt), `POST /v1/requests/{id}/reject` |

Hợp đồng: [contracts/release-api.yaml](../../contracts/release-api.yaml), xem dạng trang ở `http://localhost:8090/v1/docs`.
Dev chưa có cổng web chạy thì dựng API giả từ hợp đồng:
`npx @stoplight/prism-cli mock contracts/release-api.yaml -p 4011`.
Đổi API = sửa hợp đồng trong cùng PR; `tests/test_release_contract.py` (có Schemathesis) đỏ nếu hai bên lệch.
Từ 21/12/2026 cổng web là giao diện chính thức của khoa (không còn nhãn "giao diện mẫu"): bấm vào một môn mở bảng bên để
chuyển kỳ hoặc đổi chỗ (chọn từ danh sách), thấy môn học trước/sau; kéo thả vẫn dùng được nhưng không phải cách chính.
Bảng kỳ trong `/v1/programs/{program}` có thêm `relations` và `lo`/`hi`/`state` của từng kỳ (hợp đồng 0.3.0) để web nhóm
vẽ cùng thông tin.

## Trang Trạng thái phát hành (`/phat-hanh`)

Cho biết phiên bản nào đã tới kênh nào (email, Telegram, Teams, Discord, Zalo, Messenger, LMS, trang web), lúc mấy giờ, và
mất bao lâu. Mỗi người chỉ thấy ngành của khoa mình. Cổng web ghép giờ gửi và giờ duyệt của mình với `GET /releases` của
Delivery Service theo tag, mỗi lần mở trang, không lưu lại (ADR 0022).

| Chặng | Từ | Tới |
|---|---|---|
| Chờ duyệt | Gửi duyệt (lần cuối) | Người duyệt bấm Phát hành |
| Phát hành | Duyệt | Delivery Service nhận sự kiện (CI, merge, tag, publish) |
| Phân phối | Nhận sự kiện | Kênh hoặc hệ thống đích cuối cùng xong |
| Tổng | Gửi duyệt lần đầu | Kênh hoặc hệ thống đích cuối cùng xong |

Nút **Tải CSV** (`/phat-hanh.csv`) cho số liệu thô: thời điểm ISO theo UTC, số giây từng chặng, không có email ai. Chỉ
tính được các chặng sau khi duyệt khi publish gửi qua Delivery Service (`DELIVERY_URL`); publish gửi trực tiếp bằng
`notify.py` thì dịch vụ không biết, trang ghi "Chưa phân phối". Ở chế độ `local`, duyệt chỉ gắn tag; gửi sự kiện bằng tay
với `services/delivery/send_event.py`. Yêu cầu cũ (trước 01/2027) được điền giờ từ nhật ký khi cổng khởi động.

## Giới hạn hiện tại

- Chưa nhận file Excel/JSON tải lên (đã có ở nhánh `feature/excel-template`, sẽ nối vào sau khi thống nhất).
- Chưa thêm/bớt môn khỏi chương trình, chưa sửa danh mục môn (catalog): chỉ đổi kỳ, đổi chỗ, sửa đề cương, phát hành phiên bản.
- Tự đăng ký nhận thông báo nằm ở Delivery Service (`/subscribe`), không ở cổng web; cổng web chỉ lo tài khoản kênh của khoa.
- Một tiến trình, khóa git trong bộ nhớ: đủ cho vài khoa cùng sửa. Nhiều máy chủ sau load balancer cần chuyển khóa sang Postgres.
