# Interactive Curriculum

**Nền tảng phát hành và phân phối chương trình đào tạo có chọn lọc theo người nhận.** Khoa sửa chương trình trên một
cổng web, không cần biết Git. Mỗi thay đổi được kiểm tra và duyệt trước khi ra ngoài, được phát hành thành trang web,
PDF, tin tức. Sau đó hệ thống báo cho **đúng những người bị ảnh hưởng**, qua kênh họ chọn, không mất tin và không gửi trùng.

Dữ liệu thật: HCMIU, khoa CSE, 4 ngành CS, CE, NE, DS (Handbook 2026-2027). Đã phát hành thật tới `cs-2026.8`,
`ce-2026.8`, `ne-2026.7`, `ds-2026.6` trên [GitHub Pages](https://sondeptrys1tg.github.io/interactive-curriculum/).

## Định hướng hiện nay (từ 12/2026)

Dự án bắt đầu là khóa luận nhóm 3 người về một app kéo thả cho sinh viên lập kế hoạch học, trong đó phần DevOps chỉ lo
CI/CD. Từ giữa tháng 12/2026, định hướng đổi như sau:

| Trước | Bây giờ |
|---|---|
| Sản phẩm chính là web kéo thả của sinh viên (Dev) | Sản phẩm chính là **quy trình phát hành và phân phối**: soạn → kiểm tra → duyệt → phát hành → báo đúng người |
| DevOps phục vụ app của nhóm | Cổng web (`services/portal`) là giao diện chính cho khoa; web kéo thả của Dev nằm ngoài phạm vi trước bảo vệ ([ADR 0019](docs/adr/0019-release-api-cho-web-nhom.md)) |
| Mỗi nơi giữ một bản dữ liệu | Git là nguồn chuẩn duy nhất; DB chỉ giữ trạng thái duyệt và gửi ([ADR 0022](docs/adr/0022-git-la-nguon-chuan-db-chi-giu-trang-thai.md)) |
| Một hệ thống cho một nhóm | Nhiều bên ghép vào qua Release API, mỗi bên một khóa riêng theo khoa ([ADR 0020](docs/adr/0020-khoa-rieng-cho-tung-ben-tich-hop.md)) |
| Gửi một thông báo mỗi lần phát hành | Gửi theo đăng ký (ngành, môn, tần suất, kênh), bản tin tuần, chiến dịch nhiều bài theo lịch ([ADR 0016](docs/adr/0016-phan-phoi-theo-dang-ky-va-tai-khoan-kenh-cua-khoa.md), [ADR 0023](docs/adr/0023-chien-dich-noi-dung.md)) |

Phạm vi: HCMIU, hiện chỉ khoa CSE dùng; thiết kế sẵn để thêm khoa khác (khoa là tenant). Tên sản phẩm đề xuất:
**CurriFlow**. Hướng đi tới bảo vệ ở mục [Hướng đi tiếp theo](#hướng-đi-tiếp-theo).

## Ai dùng, làm được gì

| Vai trò | Dùng gì | Làm được gì |
|---|---|---|
| Thư ký khoa, người soạn | Cổng web (hoặc issue form, file Excel) | Đổi kỳ của môn, sửa đề cương, xem trước lỗi và ai bị ảnh hưởng, gửi duyệt; lên lịch chiến dịch giới thiệu chương trình |
| Trưởng bộ môn, người duyệt | Cổng web | Duyệt hoặc trả lại (phải khác người soạn), phát hành; kết nối tài khoản kênh của khoa (Zalo OA, Discord, Telegram...) |
| Sinh viên, giảng viên, người theo dõi | Trang `/subscribe`, email, chat | Tự đăng ký theo ngành hoặc môn, chọn kênh và tần suất, hủy một chạm; chỉ nhận tin liên quan tới mình |
| Web hoặc hệ thống khác (web nhóm, LMS, trang khoa) | Release API, JSON, RSS, iframe trên Pages | Xem trước, gửi yêu cầu, theo dõi trạng thái; tự lấy dữ liệu và tin mới |
| Quản trị nền tảng (DevOps) | GitHub, `/metrics`, cổng web `/admin` | Tạo khoa, cấp quyền, cấp khóa API, theo dõi |

## Một thay đổi đi qua hệ thống

```mermaid
flowchart LR
  A["Người soạn<br/>cổng web, Release API,<br/>issue form, Excel"] --> B["PR tự động<br/>trên GitHub"]
  B --> C{"CI: validate + Rego,<br/>đánh giá tác động"}
  C -- đỏ --> A
  C -- xanh --> D["Người duyệt<br/>bấm Phát hành"]
  D --> E["Merge, auto-tag<br/>ngành-phiên bản"]
  E --> F["Publish: ký manifest,<br/>Pages, Release,<br/>kiểm tra sau deploy"]
  F -- sai --> R["Tự rollback"]
  F --> G["Delivery Service"]
  G --> H["Email, Telegram, Teams,<br/>Discord, Zalo, Messenger<br/>(chỉ người liên quan)"]
  G --> S["Đồng bộ LMS, Pages,<br/>WordPress"]
  K["Chiến dịch nội dung<br/>(nhiều bài theo lịch)"] --> G
```

1. **Soạn.** Trên cổng web, người soạn kéo môn sang kỳ khác hoặc sửa đề cương. Cổng web cho xem trước ngay: lỗi tiên quyết, tín chỉ từng kỳ, môn bị kéo theo, sinh viên bị ảnh hưởng trực tiếp và gián tiếp, mức rủi ro. Bên ngoài làm việc tương tự qua Release API (`contracts/release-api.yaml`). Người quen Git vẫn sửa YAML và mở PR như thường.
2. **Kiểm tra.** Mỗi yêu cầu thành một PR. CI chạy `validate.py` và bộ luật Rego (hai bản cài đặt phải ra cùng kết quả), comment đánh giá tác động. Check `ci-ok` phải xanh.
3. **Duyệt.** Người duyệt của khoa, khác người soạn, bấm Phát hành. Cổng web merge PR.
4. **Phát hành.** `curriculum-autotag.yml` gắn tag `<ngành>-<phiên bản>`, `curriculum-publish.yml` build trang, JSON, PDF, tin tức, RSS, ký manifest bằng Sigstore, deploy Pages, đọc lại trang thật để so với manifest. Sai thì không gửi tin và tự rollback ([ADR 0009](docs/adr/0009-phat-hanh-ky-va-tu-rollback.md)).
5. **Phân phối.** Publish gửi một sự kiện (CloudEvents, ký HMAC) tới Delivery Service. Dịch vụ chọn người nhận theo đăng ký và tác động, ghi vào outbox Postgres, đẩy qua Redis Streams cho worker từng kênh, có ưu tiên, token bucket, circuit breaker, thử lại, hàng chết. Worker `sync` đưa LMS và các đích khác về đúng phiên bản mới nhất theo kiểu đối soát ([ADR 0012](docs/adr/0012-dong-bo-va-doi-soat.md)).
6. **Chiến dịch.** Ngoài tin phát hành, khoa có thể chia việc giới thiệu một phiên bản thành nhiều bài, đăng dần theo lịch qua kênh của khoa ([ADR 0023](docs/adr/0023-chien-dich-noi-dung.md)).

Kiến trúc chi tiết (C4, triển khai, thuộc tính chất lượng): [docs/architecture.md](docs/architecture.md). Lý do của từng
lựa chọn: 23 ADR trong [docs/adr/](docs/adr/).

## Các phần trong repo

| Phần | Thư mục | Hiện trạng | Đọc trước |
|---|---|---|---|
| Dữ liệu và luật | `curriculum/` | Chạy thật: YAML 4 ngành, danh mục môn, đề cương; `validate.py` + `policy/curriculum.rego`; công cụ đánh giá tác động, PDF, tin tức, Excel | [curriculum/README.md](curriculum/README.md) |
| Cổng web và Release API | `services/portal/` | Giao diện chính cho khoa: đăng nhập bằng email, soạn, xem trước, duyệt bốn mắt, phát hành, kênh của khoa, chiến dịch; Release API `/v1` với khóa riêng cho từng bên. Chạy bằng Compose, chưa deploy | [services/portal/README.md](services/portal/README.md) |
| Dịch vụ gửi thông báo | `services/delivery/` | API, relay, 6 worker kênh, bản tin tuần, chiến dịch, đồng bộ đích. Test end-to-end và thử tải 10.000 người nhận trong CI. Chưa deploy | [services/delivery/README.md](services/delivery/README.md) |
| Dịch vụ AI | `services/ai/` | Viết tin thay đổi theo người nhận và kênh, hỏi đáp từ bản đã phát hành (Claude, có kiểm và câu mẫu dự phòng, [ADR 0015](docs/adr/0015-ai-chi-viet-chu.md)) | [services/ai/README.md](services/ai/README.md) |
| Web của nhóm (Dev) | `apps/web/` | Khung mẫu; ngoài phạm vi trước bảo vệ. Khi làm, gọi Release API thay vì tự xử lý dữ liệu | [apps/web/README.md](apps/web/README.md) |
| CI/CD và bảo mật | `.github/`, `scripts/` | Path-filtered CI, check bắt buộc `ci-ok`, cổng bảo mật (gitleaks, Bandit, zizmor, mọi action ghim theo SHA), Dependabot | [docs/pipeline.md](docs/pipeline.md) |
| Cấu hình GitHub | `infra/terraform/github/` | Ruleset, Pages, environment, quyền Actions bằng Terraform; plan trên PR, apply khi merge, kiểm tra drift hằng tuần | [infra/terraform/github/README.md](infra/terraform/github/README.md) |
| Máy chủ | `infra/terraform/azure/`, `infra/ansible/`, `infra/vps/` | Code tạo máy, cài đặt, deploy và tự quay về bản cũ đã có và được thử trong CI; chưa có máy chủ thật | [infra/terraform/azure/README.md](infra/terraform/azure/README.md) |

## Chạy cả hệ thống bằng một lệnh

Cần Docker (Docker Desktop trên Windows). Từ thư mục gốc repo:

```bash
docker compose up -d --build --wait
python scripts/check_stack.py          # 13 mục kiểm tra; thêm --full để gửi duyệt và phát hành thử qua Release API
```

| Mở | Là gì |
|---|---|
| http://localhost:8090 | Cổng web. Đăng nhập `admin@truong.test` (quản trị), `thuky@truong.test` (soạn), `truongbm@truong.test` (duyệt); link đăng nhập hiện ngay trên trang. Tên miền `.test` không có hộp thư thật; muốn dùng email khác thì chép `.env.example` thành `.env` và sửa |
| http://localhost:8090/v1/docs | Release API cho web nhóm (token thử `dev-release-token`) |
| http://localhost:8080/subscribe | Tự đăng ký nhận tin |
| http://localhost:8025 | Hộp thư giả: mọi email hệ thống gửi |
| http://localhost:9000/admin/messages | Tin chat giả (Telegram, Teams, Discord, Zalo, Messenger) |

18 container: cổng web, Delivery Service (API, relay, 6 worker kênh, bản tin tuần, chiến dịch nội dung, đồng bộ), Postgres, Redis, AI,
Mailpit, chat giả, LMS giả. Không gửi gì ra ngoài và không đụng GitHub: "PR" là nhánh trong một repo dữ liệu riêng tạo
từ `curriculum/data` lúc chạy lần đầu. Dừng: `docker compose down`; xóa sạch để thử lại từ đầu: `docker compose down -v`.
Đang chạy stack cũ trong `services/delivery` thì tắt trước (trùng cổng): `docker compose -p delivery down`. Lỡ chạy
khi còn trùng cổng thì sau khi tắt stack cũ chạy `docker compose down` rồi `up` lại (container lỗi mạng lần trước
không tự nối lại).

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

## Ghép thêm web hoặc AI

Mỗi phần chỉ cần giữ đúng hợp đồng CI của mình; bên trong viết bằng gì cũng được.

| | Web (`apps/web/`) | AI (`services/ai/`) |
|---|---|---|
| Lệnh CI gọi | `npm ci`, `npm run lint`, `npm test`, `npm run build` | `pip install -r requirements-dev.txt`, `ruff check .`, `pytest` |
| Cổng và health | `Dockerfile` chạy cổng 3000, `GET /health` trả 200 | `Dockerfile` chạy cổng 8000, `GET /health` trả 200 |
| Ghép với phần còn lại | Gọi Release API theo `contracts/release-api.yaml` (Prism mock được) | Trả đúng `contracts/ai-api.yaml`, job `contract` kiểm tự động |

Đổi hợp đồng thì sửa file trong `contracts/` trước, trong một PR riêng. `contracts/ai-api.yaml` vẫn là bản nháp: cần đổi
`program` sang `CS, CE, NE, DS` và mã môn thật (`IT116IU`, ...).

Chạy từng phần ở máy:

```bash
cd curriculum && pip install -r requirements.txt && python tools/validate.py --data data
cd services/portal && pip install -r requirements-dev.txt && pytest
cd services/delivery && docker compose -f compose.yaml -f compose.test.yaml up -d --build --wait && python tests/e2e.py && python tests/distribution_e2e.py && python tests/campaign_e2e.py
cd services/ai && pip install -r requirements-dev.txt && pytest
cd apps/web && npm ci && npm test
```

Trên Windows, đặt `PYTHONUTF8=1` trước khi chạy các công cụ trong `curriculum/tools`.

## Hướng đi tiếp theo

Phần kỹ thuật gần như đủ. Từ nay tới bảo vệ (dự kiến giữa tháng 3/2027), dự án **không thêm tính năng mới** mà chuyển
sang chứng minh, theo ba trụ:

- **Đúng:** thay đổi được kiểm tra và duyệt trước khi ra ngoài.
- **Đến:** tới đúng người, đúng kênh, không mất, không trùng.
- **Đo:** có số liệu cho bốn câu hỏi nghiên cứu: (1) gửi có chọn lọc giảm bao nhiêu tin so với gửi cho tất cả;
  (2) phân phối có tin cậy khi kênh lỗi và tải lớn; (3) thời gian từ yêu cầu tới phát hành và tỉ lệ lỗi bị chặn so với
  quy trình thủ công; (4) người không biết code có dùng được không (SUS).

| Thời gian | Việc | Xong khi |
|---|---|---|
| 22/12 – 31/12 | Báo cáo giữa kỳ, README, phỏng vấn ngắn 5 bên liên quan | Nộp báo cáo 31/12 |
| 1/1 – 17/1 | Trang trạng thái phát hành (phiên bản × đích × kênh), mốc gửi duyệt/duyệt, chiến dịch qua Release API | Một lần phát hành thấy hết trạng thái ở một chỗ |
| 18/1 – 7/2 | Chạy thật trên một máy chủ (Compose, sao lưu và thử khôi phục, Grafana), 3-5 người của khoa dùng thử | Chạy liên tục 2 tuần, 0 tin mất |
| 8/2 – 28/2 | Script KPI, SUS, chạy lại thử tải trên máy chủ, viết kết quả | Đủ số liệu cho 4 câu hỏi |
| Tháng 3/2027 | Đóng băng, chỉ sửa lỗi, luyện demo | Buổi bảo vệ |

Không làm trước bảo vệ: web kéo thả cho sinh viên, Kafka/Kubernetes/Neo4j, trình dựng trang/S3/CDN, app di động, chuỗi
tin theo hành vi người dùng. Lộ trình kỹ thuật dài hơn ở [docs/architecture.md](docs/architecture.md#9-lộ-trình).

## Quy trình làm việc hằng ngày

1. Kéo `main` mới nhất trước khi tạo nhánh: `git checkout main && git pull`.
2. Tạo nhánh ngắn theo phần mình: `devops/status-page`, `portal/add-course`, ...
3. Mở Pull Request sớm (draft cũng được). CI chỉ chạy cho phần bạn sửa.
4. Merge khi `ci-ok` xanh. Không push thẳng vào `main`.
5. Phát hành curriculum qua cổng web, hoặc tăng `version` trong file ngành rồi merge. Không tự gắn tag bằng tay, và không
   gắn tag lên commit chưa vào `main`.
6. Thêm action mới vào workflow thì chạy `python scripts/pin_actions.py` để ghim theo SHA.
