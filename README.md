# Interactive Curriculum

Repo chung của nhóm 3 người làm khóa luận "chương trình đào tạo tương tác" (HCMIU, 4 ngành CS, CE, NE, DS).

- **Sinh viên** lập và nộp kế hoạch học bằng kéo thả, có kiểm tra tiên quyết và tín chỉ (web của Dev, AI góp ý).
- **Khoa và phòng đào tạo** sửa chương trình đào tạo mà không cần biết Git; mỗi lần sửa được kiểm tra tự động, phát hành thành trang web, PDF, tin tức, và chỉ báo cho đúng những người bị ảnh hưởng (phần DevOps).

Phần DevOps đang chạy thật trên GitHub. Web và AI vẫn là khung mẫu, chờ hai bạn còn lại đưa code thật vào.

## Hệ thống hoạt động thế nào

Chương trình đào tạo được lưu như code: mỗi ngành là một file YAML trong `curriculum/data/programs/`, danh mục môn ở `curriculum/data/catalog.yaml`. Một lần thay đổi đi qua 6 bước, tất cả đều nằm trên GitHub:

```mermaid
flowchart LR
  A["Người sửa<br/>(issue form trên web<br/>hoặc PR)"] --> B["Bot mở PR<br/>yeu-cau/&lt;n&gt;"]
  B --> C{"CI: validate,<br/>Rego, đánh giá<br/>tác động"}
  C -- đỏ --> A
  C -- xanh, merge --> D["Auto-tag<br/>&lt;ngành&gt;-&lt;phiên bản&gt;"]
  D --> E["Publish"]
  E --> P["GitHub Pages<br/>web, JSON, PDF,<br/>tin tức, RSS"]
  E --> R["GitHub Release<br/>+ báo cáo thay đổi"]
  E --> N["Thông báo<br/>Teams, Telegram,<br/>email từng người"]
```

1. **Gửi yêu cầu.** Người không biết Git mở một trong 3 issue form (sửa đề cương môn, đổi kỳ học, phát hành phiên bản). Người biết Git sửa YAML và mở PR như bình thường. Bên ngoài muốn gửi cả một phiên bản thì tải file Excel trên Pages về sửa rồi upload vào `curriculum/bundles/`; CI chỉ kiểm tra và báo cáo, chưa phát hành (xem `curriculum/bundles/README.md`).
2. **Bot tạo PR.** `curriculum-requests.yml` đọc issue, dùng `tools/apply_request.py` sửa YAML và mở PR `yeu-cau/<số issue>`. Yêu cầu sai thì bot comment lỗi vào issue.
3. **CI kiểm tra.** `ci.yml` chạy `validate.py` và bộ luật Rego (tiên quyết, 14-24 tín chỉ kỳ chính, tối đa 12 kỳ hè, điều kiện luận văn), so hai bộ luật phải ra cùng kết quả, rồi comment lên PR: môn bị kéo theo qua chuỗi tiên quyết, tín chỉ từng kỳ trước/sau, sinh viên bị ảnh hưởng trực tiếp và gián tiếp, mức rủi ro. Check `ci-ok` phải xanh mới merge được.
4. **Merge và gắn tag.** Ruleset của `main` bắt buộc qua PR. Khi merge, `curriculum-autotag.yml` thấy `version` của ngành đổi thì gắn tag `<ngành>-<phiên bản>` (ví dụ `cs-2026.5`) và gọi publish.
5. **Publish.** `curriculum-publish.yml`: `build` (validate lại, changelog, đánh giá tác động, xuất JSON, báo cáo, tin tức, PDF, rồi manifest SHA-256 của mọi file và chữ ký Sigstore) → `deploy` (GitHub Pages, environment `github-pages` chỉ nhận tag dạng `*-*.*`) → `verify` (đọc lại trang thật, từng file phải khớp manifest đã ký) → `release` (GitHub Release kèm trang đã build, manifest, chữ ký) và `wordpress` (tự bỏ qua khi chưa cấu hình) → `notify`. Nếu `verify` sai: không gửi thông báo, Release bị đánh dấu lỗi, mở issue sự cố và `curriculum-rollback.yml` tự deploy lại bản tốt gần nhất ([ADR 0009](docs/adr/0009-phat-hanh-ky-va-tu-rollback.md)).
6. **Thông báo.** Tin chung vào Teams và Telegram, rồi email riêng: sinh viên bị ảnh hưởng trực tiếp, sinh viên bị ảnh hưởng gián tiếp, giảng viên dạy môn bị đổi. Ai không liên quan thì không nhận tin. `tools/send_notifications.sh` gửi qua Delivery Service khi có biến `DELIVERY_URL` (chạy lại không gửi trùng, có nhật ký), không có hoặc dịch vụ không nhận thì gửi thẳng bằng `tools/notify.py` ([ADR 0010](docs/adr/0010-publish-gui-qua-delivery-service.md)).

Phiên bản đã phát hành: `cs-2026.6`, `ce-2026.6`, `ne-2026.6`, `ds-2026.6`.

Chi tiết kiến trúc (sơ đồ C4, luồng chạy, triển khai, thuộc tính chất lượng) ở [docs/architecture.md](docs/architecture.md). Lý do của từng lựa chọn lớn ở [docs/adr/](docs/adr/).

## Các phần trong repo

| Phần | Người phụ trách | Thư mục | Hiện trạng | Đọc trước |
|---|---|---|---|---|
| Web (frontend + backend) | Dev | `apps/web/` | Khung mẫu Node.js, chờ app thật | [apps/web/README.md](apps/web/README.md) |
| Dịch vụ AI | AI | `services/ai/` | Viết thông báo theo người nhận/kênh và hỏi đáp chương trình bằng Claude, có câu mẫu dự phòng ([ADR 0015](docs/adr/0015-ai-chi-viet-chu.md)). Nhận xét kế hoạch học vẫn là khung mẫu chờ mô hình thật | [services/ai/README.md](services/ai/README.md) |
| Hợp đồng API web ↔ AI | Dev + AI | `contracts/ai-api.yaml` | Bản nháp, cần Dev và AI cùng chốt | Mục "Hợp đồng API" bên dưới |
| Curriculum-as-Code | DevOps | `curriculum/` | Chạy thật: dữ liệu, luật kiểm tra, công cụ phát hành | [curriculum/README.md](curriculum/README.md) |
| Cổng web phát hành | DevOps | `services/portal/` | Cho người không biết code, không cần GitHub: đăng nhập bằng email, kéo thả đổi kỳ, sửa đề cương, xem trước kiểm tra và tác động, duyệt bốn mắt theo khoa, phát hành bằng PR + `ci-ok` ([ADR 0014](docs/adr/0014-cong-web-cho-nguoi-khong-biet-code.md)). Chạy thử được, chưa deploy | [services/portal/README.md](services/portal/README.md) |
| Dịch vụ gửi thông báo | DevOps | `services/delivery/` | Chạy bằng Compose, test end-to-end trong CI. Publish gọi tới khi có biến `DELIVERY_URL`; chưa đặt biến này thì gửi thẳng bằng `notify.py`. Worker `sync` đồng bộ LMS và kiểm tra Pages theo kiểu đối soát (ADR 0012) | [services/delivery/README.md](services/delivery/README.md) |
| Cấu hình repo GitHub | DevOps | `infra/terraform/github/` | Ruleset, Pages, environment, quyền Actions dưới dạng Terraform. Plan trên PR, apply khi merge, kiểm tra drift mỗi thứ Hai | [infra/terraform/github/README.md](infra/terraform/github/README.md) |
| Ghép hệ thống, CI/CD | DevOps | `infra/compose/`, `scripts/`, `.github/` | Chạy thật | [docs/pipeline.md](docs/pipeline.md) |
| Máy chủ Delivery Service | DevOps | `infra/terraform/azure/`, `infra/ansible/` | Terraform tạo máy Azure, Ansible cài và chạy, `delivery-deploy.yml` deploy sau mỗi merge, tự quay về image cũ khi bản mới hỏng. Chờ tạo tài khoản Azure | [infra/terraform/azure/README.md](infra/terraform/azure/README.md) |
| Máy chủ WordPress (tùy chọn) | DevOps | `infra/vps/` | Có sẵn script, chưa dùng (tin tức đang đăng trên Pages) | [infra/vps/setup.sh](infra/vps/setup.sh) |

### Dịch vụ gửi thông báo (`services/delivery/`)

Đây là bản tin cậy của bước 6, để thay `notify.py` khi số người nhận lớn hoặc kênh gửi hay lỗi:

- API nhận sự kiện phát hành dạng CloudEvents, ký HMAC (`X-Signature-256`).
- Mỗi tin là một dòng trong bảng outbox của Postgres, khóa chống trùng `tag|kênh|người nhận`. Gửi lại bao nhiêu lần cũng không trùng.
- Relay ghi xong vào Postgres mới đẩy sang Redis Streams, mỗi kênh một stream và một worker.
- Worker gửi lỗi tạm thời (429, 5xx, mất mạng) thì thử lại với backoff; lỗi vĩnh viễn hoặc quá số lần thì chuyển sang trạng thái `dead`, gửi lại được qua API.
- Có trang để người nhận tự chọn kênh hoặc hủy nhận, và `/metrics` cho Prometheus.
- Ai cũng tự đăng ký được (`/subscribe`, xác nhận hai bước) theo ngành hoặc theo môn, nhận ngay hoặc gộp mỗi tuần. Kênh
  gồm email, Telegram, Teams, Discord, Zalo OA, Messenger; mỗi khoa tự kết nối tài khoản kênh của mình trên cổng web,
  token được mã hóa ([ADR 0016](docs/adr/0016-phan-phoi-theo-dang-ky-va-tai-khoan-kenh-cua-khoa.md)).

Test trong CI dựng toàn bộ bằng Compose với Mailpit và Telegram/Teams giả có tiêm lỗi: 334 người nhận, giết worker giữa chừng, kết quả 0 tin mất, 0 tin trùng. CI còn chạy đúng script gửi của publish trên stack đó: qua dịch vụ, chạy lại cùng tag không có email mới, tắt API thì chuyển sang gửi trực tiếp và vẫn đủ người nhận.

## Dữ liệu trên GitHub Pages

Dev và AI **không cần tự nhập dữ liệu môn học**. Mỗi lần phát hành, dữ liệu được đưa lên `https://sondeptrys1tg.github.io/interactive-curriculum/`:

| Đường dẫn | Nội dung |
|---|---|
| `catalog.json` | Danh mục môn: mã (ví dụ `IT116IU`), tên, tín chỉ lý thuyết + thực hành |
| `<ngành>.json`, `<ngành>.html` | `cs`, `ce`, `ne`, `ds`: lộ trình từng kỳ, nhóm tự chọn, quan hệ môn, quy định tín chỉ |
| `reports/<tag>.json`, `reports/<tag>.html` | Báo cáo thay đổi của mỗi lần phát hành |
| `pdf/<ngành>.pdf` | Chương trình đào tạo kèm diễn giải từng môn |
| `xlsx/<ngành>.xlsx` | File Excel của phiên bản hiện tại, để người không viết code tải về sửa rồi gửi lại |
| `tin-tuc/<tag>.html` | Bài tin của mỗi lần phát hành |
| `feed.xml`, `feed-<ngành>.xml`, `news.json` | RSS 2.0 và JSON Feed để trang khoa, Moodle hoặc app khác tự lấy tin |
| `embed.html`, `embed-<ngành>.html` | Danh sách tin gọn để nhúng bằng iframe |

Nguồn gốc là các file YAML trong `curriculum/data/`, lấy từ HCMIU SCSE Handbook 2026-2027 và đã đối chiếu tay. Luật kiểm tra kế hoạch nằm ở `curriculum/tools/validate.py` và `curriculum/policy/curriculum.rego`. Web và AI nên dùng lại bộ luật này thay vì tự viết lại.

## Quy tắc để làm riêng mà vẫn ghép được

Mỗi phần chỉ cần giữ đúng **"hợp đồng CI"** của mình. Bên trong viết bằng gì cũng được.

| | Web (`apps/web/`) | AI (`services/ai/`) |
|---|---|---|
| Lệnh CI gọi | `npm ci`, `npm run lint`, `npm test`, `npm run build` | `pip install -r requirements-dev.txt`, `ruff check .`, `pytest` |
| Cổng và health | `Dockerfile` chạy cổng 3000, `GET /health` trả 200 | `Dockerfile` chạy cổng 8000, `GET /health` trả 200 |
| Cấu hình | Đọc địa chỉ AI từ `AI_URL`, không hardcode | Mô hình lớn không commit vào Git, tải lúc build hoặc lúc khởi động |
| Ràng buộc với bên kia | Gọi AI đúng `contracts/ai-api.yaml` | Trả đúng `contracts/ai-api.yaml`, job `contract` kiểm tự động |

Đổi công cụ (pnpm, Next.js, Poetry, ...) thì báo DevOps để sửa `.github/workflows/ci.yml`.

## Chạy cả hệ thống bằng một lệnh

Cần Docker (Docker Desktop trên Windows). Từ thư mục gốc repo:

```bash
docker compose up -d --build --wait
python scripts/check_stack.py          # 13 mục kiểm tra; thêm --full để gửi duyệt và phát hành thử qua Release API
```

| Mở | Là gì |
|---|---|
| http://localhost:8090 | Cổng web. Đăng nhập `admin@hcmiu.edu.vn` (quản trị), `thuky@hcmiu.edu.vn` (soạn), `truongbm@hcmiu.edu.vn` (duyệt); link đăng nhập hiện ngay trên trang |
| http://localhost:8090/v1/docs | Release API cho web nhóm (token thử `dev-release-token`) |
| http://localhost:8080/subscribe | Tự đăng ký nhận tin |
| http://localhost:8025 | Hộp thư giả: mọi email hệ thống gửi |
| http://localhost:9000/admin/messages | Tin chat giả (Telegram, Teams, Discord, Zalo, Messenger) |

17 container: cổng web, Delivery Service (API, relay, 6 worker kênh, bản tin tuần, đồng bộ), Postgres, Redis, AI,
Mailpit, chat giả, LMS giả. Không gửi gì ra ngoài và không đụng GitHub: "PR" là nhánh trong một repo dữ liệu riêng tạo
từ `curriculum/data` lúc chạy lần đầu. Dừng: `docker compose down`; xóa sạch để thử lại từ đầu: `docker compose down -v`.
Đang chạy stack cũ trong `services/delivery` thì tắt trước (trùng cổng): `docker compose -p delivery down`. Lỡ chạy
khi còn trùng cổng thì sau khi tắt stack cũ chạy `docker compose down` rồi `up` lại (container lỗi mạng lần trước
không tự nối lại).

## Hợp đồng API

`contracts/release-api.yaml` là điểm ghép giữa web và phần phát hành: web làm giao diện kéo thả, gọi Release API của
cổng web để xem trước, gửi duyệt, duyệt và theo dõi (ADR 0019, hướng dẫn ở `services/portal/README.md`).

`contracts/ai-api.yaml` (OpenAPI 3.1) là **điểm ghép duy nhất** giữa web và AI.

- Muốn đổi định dạng request hoặc response thì sửa file này trước, trong một Pull Request riêng mà cả Dev và AI cùng duyệt.
- Khi AI chưa xong, Dev chạy AI giả sinh từ hợp đồng (Prism), nên không phải chờ AI.
- **Việc cần chốt sớm:** `program` mới chỉ có `IT, CS, DS` và ví dụ dùng mã môn giả như `MTH101`. Cần đổi sang 4 ngành `CS, CE, NE, DS` và mã môn thật (`IT116IU`, ...).

## Chạy ở máy

```bash
# Từng phần
cd apps/web && npm ci && npm test
cd services/ai && pip install -r requirements-dev.txt && pytest
cd curriculum && pip install -r requirements.txt && python tools/validate.py --data data
cd services/delivery && docker compose -f compose.yaml -f compose.test.yaml up -d --build --wait && python tests/e2e.py && python tests/distribution_e2e.py
cd services/portal && pip install -r requirements-dev.txt && pytest

# Ghép web + AI (cần Docker) và kiểm tra nhanh
docker compose -f infra/compose/docker-compose.yml up --build --wait -d
bash scripts/smoke-test.sh
docker compose -f infra/compose/docker-compose.yml down

# Dev làm web với AI giả, không cần code AI
AI_URL=http://ai-mock:8000 docker compose -f infra/compose/docker-compose.yml --profile mock up --no-deps web ai-mock
```

Trên Windows, đặt `PYTHONUTF8=1` trước khi chạy các công cụ trong `curriculum/tools`.

## Các workflow

| Workflow | Khi nào chạy | Việc làm |
|---|---|---|
| `ci.yml` | Mọi PR, merge vào main | Chỉ chạy phần có thay đổi: web, ai, contract (AI khớp hợp đồng), curriculum (validate, Rego, comment đánh giá tác động), publish-e2e (dựng thử PDF, báo cáo, tin tức, RSS và đăng bài lên một WordPress chạy bằng Docker, rồi xóa, sửa tay, tắt website để thử đối soát), delivery (dựng dịch vụ gửi thông báo, chạy test end-to-end), portal (test cổng web trên repo git tạm và với API GitHub giả). Job `ci-ok` gom kết quả và là check bắt buộc. |
| `curriculum-requests.yml` | Issue có nhãn `yeu-cau-curriculum` | Biến issue form thành PR `yeu-cau/<n>`, hoặc comment lỗi vào issue. |
| `curriculum-bundles.yml` | PR sửa `curriculum/bundles/*.json` hoặc `*.xlsx` | Bên ngoài gửi cả một phiên bản bằng JSON (`schema/bundle.schema.json`) hoặc file Excel (`tools/excel.py` chuyển sang JSON, lỗi báo theo sheet và dòng): kiểm tra, dựng PDF và báo cáo so sánh, comment lên PR. |
| `curriculum-autotag.yml` | Merge vào main có đổi `version` | Gắn tag `<ngành>-<phiên bản>` và gọi publish. |
| `curriculum-publish.yml` | Tag `<ngành>-<phiên bản>` | Build, ký manifest, deploy Pages, kiểm tra trang sau deploy, GitHub Release, (WordPress), thông báo. Kiểm tra sai thì mở issue sự cố và gọi rollback. Bấm tay chọn `hong-file` để thử. |
| `curriculum-rollback.yml` | Publish kiểm tra sai, hoặc bấm tay | Deploy lại file đã build của bản tốt gần nhất (hoặc bản chỉ định) sau khi kiểm tra chữ ký và từng file, kiểm tra lại trang, ghi kết quả và thời gian khôi phục vào issue. |
| `wordpress-reconcile.yml` | Mỗi 3 giờ, bấm tay | So website WordPress với bản phát hành mới nhất của từng ngành: thiếu thì đăng lại, trang bản cũ thì cập nhật, bị sửa tay thì mở issue (ô `fix_drift` để ghi đè). Chưa có secret `WP_*` thì bỏ qua. |
| `integration.yml` | Merge vào main, 2h sáng mỗi ngày, bấm tay | Ghép web + ai bằng Compose, smoke test, đẩy image lên GHCR, quét Trivy. |
| `terraform-github.yml` | PR hoặc merge sửa `infra/terraform/github/`, 8h sáng thứ Hai, bấm tay | Plan và comment lên PR; merge thì apply; hằng tuần so cài đặt thật với code, lệch thì mở issue. |

## Quy trình làm việc hằng ngày

1. Kéo `main` mới nhất trước khi tạo nhánh: `git checkout main && git pull`.
2. Tạo nhánh ngắn theo phần mình: `web/login-page`, `ai/plan-review-model`, `devops/compose-db`, ...
3. Mở Pull Request sớm (draft cũng được). CI chỉ chạy cho phần bạn sửa.
4. Merge khi `ci-ok` xanh. Không push thẳng vào `main`.
5. Phát hành curriculum bằng cách tăng `version` trong file ngành và merge. Không tự gắn tag bằng tay, và không gắn tag lên commit chưa vào `main`.

Khi cả nhóm đã vào repo, DevOps sẽ thay username thật vào `.github/CODEOWNERS` và bật lại yêu cầu 1 người duyệt.
