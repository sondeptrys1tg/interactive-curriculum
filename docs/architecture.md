# Kiến trúc giải pháp

Tài liệu này mô tả hệ thống phát hành và phân phối chương trình đào tạo theo góc nhìn kiến trúc: ai dùng, gồm những khối nào, dữ liệu nằm ở đâu, một lần phát hành chạy ra sao, chạy ở đâu, và hệ thống phải đạt những thuộc tính chất lượng nào. Lý do của từng lựa chọn nằm ở [adr/](adr/).

Trạng thái: 19/12/2026 (main sau PR #116). Phần đánh dấu *(dự kiến)* chưa làm.

## 1. Yếu tố dẫn dắt

**Vấn đề.** Chương trình đào tạo hiện được sửa trong Word/PDF, kiểm tra bằng mắt, gửi thông báo cho tất cả mọi người. Lỗi tiên quyết hoặc tín chỉ lọt ra ngoài, sinh viên không biết thay đổi nào liên quan đến mình, và không ai biết website, LMS, PDF đang hiện phiên bản nào.

**Bên liên quan.**

| Bên | Cần gì |
|---|---|
| Phòng đào tạo, khoa | Sửa chương trình mà không cần biết Git; biết trước một thay đổi ảnh hưởng ai; người khác duyệt trước khi phát hành |
| Giảng viên | Biết môn mình dạy có đổi đề cương hoặc kỳ học không |
| Sinh viên | Chỉ nhận tin khi thay đổi liên quan đến mình, trên kênh mình chọn; xem chương trình mới nhất ở một chỗ |
| Website trường, LMS, bên tích hợp | Luôn có đúng phiên bản đã phát hành; đọc hoặc gửi yêu cầu qua API có hợp đồng |
| Giáo viên hướng dẫn, hội đồng | Bằng chứng đo được rằng giải pháp tốt hơn quy trình cũ |

**Phạm vi.** Hiện tại: Trường CSE của HCMIU, 4 ngành thật (CS, CE, NE, DS). Thiết kế cho nhiều khoa (khoa là tenant), việc thêm khoa khác hay trường khác là hướng phát triển. Web lập kế hoạch học cho sinh viên nằm ngoài phạm vi; cổng web (`services/portal`) là giao diện chính thức.

**Ràng buộc.** Chi phí gần 0 (GitHub Pro, gói miễn phí, khoảng 110 USD credit AWS); không có SSO hay API của hệ thống trường; dữ liệu sinh viên là dữ liệu cá nhân; Zalo OA và Messenger chưa có tài khoản đã xác minh nên chạy giả lập.

**Thuộc tính chất lượng ưu tiên** (từ cao xuống): đúng đắn của dữ liệu, truy vết được, tin cậy khi phân phối (không mất, không trùng, các kênh không lệch phiên bản), dễ dùng cho người không biết Git, chi phí, bảo mật dữ liệu cá nhân.

## 2. Ngữ cảnh (C4 mức 1)

```mermaid
flowchart TB
  staff["Phòng đào tạo, khoa<br/>(không dùng Git)"]
  devops["DevOps<br/>(dùng Git)"]
  partner["Bên tích hợp<br/>(web nhóm, hệ thống khác)"]
  student["Sinh viên"]
  teacher["Giảng viên"]
  sys["Hệ thống phát hành và phân phối<br/>chương trình đào tạo"]
  gh["GitHub<br/>(repo, Actions, Pages, Releases)"]
  chat["Teams, Telegram, Discord<br/>(Zalo, Messenger giả lập)"]
  mail["Máy chủ SMTP"]
  site["Website trường (WordPress),<br/>LMS, trang khoa"]

  staff -- "cổng web" --> sys
  partner -- "Release API /v1" --> sys
  devops -- "PR" --> sys
  sys -- "chạy trên" --- gh
  sys -- "tin theo người, theo nhóm" --> chat
  sys -- "email riêng" --> mail --> student & teacher
  student -- "tự đăng ký kênh, chủ đề" --> sys
  sys -- "đẩy và đối soát" --> site
  site -- "RSS, iframe, JSON" --> sys
```

## 3. Nguồn dữ liệu

Mỗi loại dữ liệu có đúng một nơi được sửa ([ADR 0022](adr/0022-git-la-nguon-chuan-db-chi-giu-trang-thai.md)):

| Dữ liệu | Nơi lưu | Ai được sửa |
|---|---|---|
| Chương trình, danh mục môn, đề cương | YAML trong Git (`curriculum/data`) | Chỉ qua PR có `ci-ok` (cổng web, Release API, issue form, người dùng Git) |
| Bản nháp (`ops`), trạng thái duyệt, thành viên khoa, khóa API, nhật ký | DB của cổng web | Cổng web |
| Người đăng ký, lượt gửi, thử lại, hàng chết, trạng thái đồng bộ đích, tài khoản kênh của khoa, chiến dịch nội dung và lịch đăng bài | Postgres của Delivery Service | Delivery Service (cổng web gọi API) |
| HTML, JSON, PDF, tin tức, RSS, báo cáo, manifest | Sinh từ tag khi phát hành | Không ai sửa tay |

Danh sách người nhận thật không nằm trong Git: nằm trong secret `SUBSCRIBERS_YAML` và trong Postgres của Delivery Service ([ADR 0020](adr/0020-khoa-rieng-cho-tung-ben-tich-hop.md)).

## 4. Các khối (C4 mức 2)

```mermaid
flowchart LR
  subgraph portal["services/portal"]
    ui["Giao diện web<br/>soạn, xem trước, duyệt"]
    rapi["Release API /v1<br/>khóa riêng mỗi bên"]
    pdb[("DB cổng web<br/>requests, ops, khoa")]
    emb["Trang nhúng /nhung"]
  end
  subgraph repo["Repo GitHub"]
    data[("curriculum/data<br/>YAML")]
    forms["Issue forms,<br/>bundles/*.xlsx|json"]
    ci["ci.yml<br/>validate.py + Rego,<br/>impact.py, bảo mật"]
    tag["curriculum-autotag"]
    pub["curriculum-publish<br/>build, ký, deploy,<br/>kiểm tra, rollback"]
    wpr["wordpress-reconcile<br/>3 giờ một lần"]
  end
  pages[("Pages, Releases<br/>HTML, JSON, PDF,<br/>RSS, báo cáo")]
  subgraph delivery["services/delivery"]
    dapi["API<br/>CloudEvents + HMAC,<br/>/subscribe"]
    dpg[("Postgres<br/>outbox, deliveries,<br/>sync_targets")]
    relay["Relay"]
    rs[("Redis Streams<br/>ưu tiên")]
    wk["Worker theo kênh<br/>token bucket,<br/>circuit breaker"]
    sync["Worker sync<br/>đối soát"]
    dig["Bản tin tuần"]
  end
  ai["services/ai<br/>tóm tắt, hỏi đáp"]
  ext["Email, Teams, Telegram,<br/>Discord, Zalo, Messenger"]
  lms["LMS"]
  wp["WordPress"]

  ui & rapi --> pdb
  pdb -- "ops → nhánh → PR" --> data
  forms --> data
  data --> ci --> tag --> pub --> pages
  pub -- "sự kiện phát hành" --> dapi
  dapi --> dpg --> relay --> rs --> wk --> ext
  dpg --> sync --> lms
  sync -. "quan sát" .-> pages
  dpg --> dig --> rs
  pub --> wp
  wpr --> wp
  ui & emb --> ai
```

| Khối | Công nghệ | Trách nhiệm | ADR |
|---|---|---|---|
| Dữ liệu curriculum | YAML + JSON Schema | Nguồn chuẩn duy nhất; mỗi ngành có `version`, phát hành bằng tag `<ngành>-<năm>.<số>` | 0001, 0022 |
| Luật kiểm tra | `validate.py` và `policy/curriculum.rego` | Hai bản cài đặt cùng bộ luật, CI so kết quả | 0004 |
| Đánh giá tác động | `impact.py`, `bundle.py compare` | Môn bị kéo theo, sinh viên trực tiếp/gián tiếp, giảng viên, mức rủi ro | |
| Cổng web | FastAPI, Jinja, SQLite/Postgres | Đăng nhập bằng link email, khoa là tenant, vai trò soạn/duyệt, bốn mắt; lưu `ops`, mở PR, chờ `ci-ok`, merge | 0014 |
| Release API | `/v1` trong cổng web, `contracts/release-api.yaml` | Cho bên tích hợp: xem chương trình, xem trước, gửi yêu cầu, duyệt, từ chối; kiểm thử hợp đồng bằng Schemathesis | 0019, 0020 |
| Kênh cho người không dùng cổng | Issue forms, `apply_request.py`; Excel/JSON qua `bundles/` | Biến form hoặc file thành PR có kiểm tra | 0005 |
| Phát hành | GitHub Actions, Pages, Releases | Xuất HTML, JSON, PDF, tin tức, RSS, JSON Feed, iframe; manifest có chữ ký, kiểm tra sau deploy, tự rollback | 0003, 0009 |
| Phân phối | Delivery Service: FastAPI, Postgres outbox, Redis Streams | Đăng ký theo chủ đề, xác nhận hai bước, bản tin tuần, chiến dịch nội dung (nhiều bài đăng theo lịch), tài khoản kênh riêng của khoa, ưu tiên, token bucket, circuit breaker, chống trùng, hàng chết | 0006, 0010, 0016, 0017, 0023 |
| Đồng bộ đích | Worker `sync`, `wordpress.py --reconcile` | Đưa LMS, Pages, WordPress về đúng phiên bản; không rollback khi đích sập; sửa tay thì báo | 0012, 0013 |
| Nhúng | `/nhung` của cổng web, `embed.js` | Trang chỉ đọc nhúng vào web trường, danh sách origin được phép | 0018 |
| AI | `services/ai` | Viết tin thay đổi theo người nhận và kênh, hỏi đáp từ bản đã phát hành; có bộ kiểm và câu mẫu dự phòng | 0015 |
| Cấu hình nền tảng | Terraform (`integrations/github`) | Ruleset, Pages, environment, quyền token dưới dạng code, phát hiện drift | 0007 |
| Bảo mật trong CI | gitleaks, Bandit, zizmor, ghim action theo SHA, Trivy, Dependabot | Chặn bí mật, lỗi bảo mật và action không ghim ngay trong `ci-ok` | 0021 |

## 5. Một lần phát hành chạy thế nào

```mermaid
sequenceDiagram
  actor E as Người soạn (khoa)
  actor A as Người duyệt
  participant W as Cổng web
  participant G as GitHub (PR, CI)
  participant P as Publish
  participant S as Pages, WordPress
  participant D as Delivery Service
  participant N as Kênh, LMS
  E->>W: Kéo môn sang kỳ khác, sửa đề cương
  W-->>E: Xem trước: lỗi bằng tiếng Việt, rủi ro, số người bị ảnh hưởng
  E->>W: Gửi duyệt (lưu ops)
  A->>W: Duyệt (không phải người soạn)
  W->>G: Áp ops lên main, mở PR, chờ ci-ok
  G-->>W: ci-ok xanh
  W->>G: Merge
  G->>P: autotag cs-<phiên bản mới>, dispatch publish
  P->>P: validate, impact, export, PDF, báo cáo, tin tức, ký manifest
  P->>S: Deploy Pages, ghi Release, đăng WordPress
  P->>P: Kiểm tra sau deploy; sai thì tự rollback
  P->>D: Sự kiện phát hành (CloudEvents, HMAC)
  D->>N: Tin cho từng người bị ảnh hưởng theo kênh họ chọn; đẩy LMS
```

Nếu CI đỏ, PR không merge được và không có gì được phát hành. Nếu kiểm tra sau deploy sai, Pages tự về bản trước. Nếu một kênh lỗi, tin ở lại hàng đợi và được thử lại; breaker mở thì không gọi kênh đó nữa cho đến khi nó sống lại; tin không thể giao vào hàng chết và gửi lại được bằng `POST /events/{id}/retry`. Nếu LMS hay WordPress sập, phát hành vẫn thành công; đối soát đưa chúng về đúng phiên bản khi sống lại.

## 6. Triển khai

| Thành phần | Hiện tại | Dự kiến |
|---|---|---|
| Kiểm tra, phát hành | Runner GitHub-hosted | Giữ nguyên |
| Trang web, dữ liệu | GitHub Pages | Giữ nguyên |
| Cổng web, Delivery Service, AI | Chạy bằng một lệnh `docker compose up -d --build --wait` ở gốc repo (cổng web 8090, Delivery 8080, AI 8000, Mailpit, chat giả, LMS giả); CI chạy cùng bộ này (job `stack`). Chưa triển khai lên máy chủ nào | Một máy chủ cloud (code Terraform + Ansible cho Azure đã có, [ADR 0011](adr/0011-delivery-service-tren-azure.md); đang cân nhắc AWS) |
| DB cổng web | SQLite khi thử | Postgres |
| Quan sát | `/metrics` kiểu Prometheus, log của Actions, step summary | Grafana và cảnh báo; bảng trạng thái phát hành theo phiên bản × kênh trong cổng web |
| State hạ tầng | HCP Terraform | Giữ nguyên |
| Image | GHCR, quét Trivy | Giữ nguyên |

Kubernetes không dùng: một máy chạy Compose đủ cho quy mô HCMIU ([ADR 0008](adr/0008-chua-dung-kubernetes.md), số đo ở mục 7).

## 7. Kịch bản thuộc tính chất lượng

Mỗi kịch bản viết theo dạng: tác nhân, tình huống, phản ứng mong muốn, thước đo. Cột cuối ghi bằng chứng đã có hoặc thí nghiệm sẽ làm. Số thử tải lấy từ [services/delivery/experiments](../services/delivery/experiments/README.md): 10.000 người nhận, 4 ngành phát hành cùng lúc, một máy Docker Compose.

| # | Thuộc tính | Kịch bản | Thước đo | Bằng chứng |
|---|---|---|---|---|
| Q1 | Đúng đắn | Người sửa đặt môn trước môn tiên quyết của nó | CI đỏ, PR không merge được | Thí nghiệm tiêm lỗi: 874/874 dữ liệu sai bị bắt, 0/111 báo nhầm (`curriculum/experiments/fault-injection`) |
| Q2 | Đúng đắn | Hai bản luật Python và Rego cho kết quả khác nhau | CI đỏ ở bước so sánh | 985/985 trường hợp khớp |
| Q3 | Truy vết | Hỏi "ai đổi kỳ của IT013IU, khi nào, ai duyệt" | Trả lời được từ PR, tag, nhật ký cổng web | Yêu cầu cổng web ghi `Requested-by:` trong commit; manifest có chữ ký |
| Q4 | Tin cậy gửi tin | Worker email bị giết khi đã gửi 30% | 0 tin mất, 0 tin trùng | 0 / 0 (thử tải) |
| Q5 | Tin cậy gửi tin | Máy chủ email trả lỗi 5 phút khi đang gửi | 0 tin chết; không phí lần thử | 0 tin chết; lần thử bị phí 44.856 → 14 nhờ circuit breaker (trung vị 3 lượt) |
| Q6 | Hiệu năng | 3 worker mỗi kênh gửi qua nền tảng có giới hạn tốc độ | Ít lỗi 429 | 3.504 → 275 lần 429 (−92%, trung vị 3 lượt) nhờ token bucket chung |
| Q7 | Đúng thứ tự | Sinh viên có môn bị đổi và người chỉ theo dõi ngành cùng chờ | Người bị ảnh hưởng nhận trước | p95 email 43 s → 24 s cho sinh viên bị ảnh hưởng |
| Q8 | Tin cậy gửi tin | Khởi động lại Redis khi đang gửi | 0 mất; trùng trong cam kết "ít nhất một lần" | 0 mất, 4 trùng; *(dự kiến)* đo lại vài lần, tìm nguyên nhân |
| Q9 | Dễ dùng | Người không biết Git đổi kỳ học của một môn | Xong trên cổng web, không cần hỏi DevOps | Đã thử bằng issue form 15/11 (`cs-2026.5`); *(dự kiến)* SUS với 3-5 người |
| Q10 | Đúng người nhận | Đổi 2 môn của CS | Chỉ sinh viên và giảng viên liên quan nhận tin | `cs-2026.2`: chỉ SV001 trực tiếp, SV002 gián tiếp |
| Q11 | Đồng bộ | LMS sập đúng lúc phát hành, sau đó có người sửa tay LMS | Không rollback; LMS tự khớp khi sống lại | `tests/sync_e2e.py`: khớp khoảng 3 giây sau khi sống lại, đẩy đúng 1 lần |
| Q12 | Đồng bộ | WordPress sập lúc phát hành, hoặc có người xóa bài | Thông báo vẫn gửi; trong 3 giờ website có lại bài đúng bản | Job `publish-e2e` ([ADR 0013](adr/0013-doi-soat-wordpress.md)) |
| Q13 | Bảo mật | Ai đó gửi sự kiện giả, hoặc dùng khóa API ngoài phạm vi khoa | Bị từ chối | Test chữ ký HMAC; test phạm vi khóa API |
| Q14 | Quan sát | Người vận hành hỏi "bản cs-2026.9 đã tới những đâu" | Một trang trả lời theo từng đích và kênh | *(dự kiến)* trang "Trạng thái phát hành" + `GET /v1/releases/{tag}/status` |

## 8. Vấn đề xuyên suốt

- **Dữ liệu cá nhân.** `curriculum/subscribers.yaml` chỉ còn dữ liệu giả (CI kiểm tra bằng `scripts/check_pii.py`); danh sách thật ở secret `SUBSCRIBERS_YAML` và Postgres của Delivery Service. Tài khoản thử và test chỉ dùng tên miền `.test`; email quản trị và thành viên demo đặt qua biến môi trường (`PORTAL_ADMINS`, `PORTAL_DEMO_MEMBERS`, file `.env` không vào Git), CI chặn cả địa chỉ Gmail lẫn tên miền trường (`*.edu`, `*.edu.vn`). Lịch sử Git cũ vẫn còn 2 email trước đây. Xem trước chỉ trả số người bị ảnh hưởng, không trả mã sinh viên.
- **Bí mật.** Token nằm trong GitHub Secrets hoặc biến môi trường; tài khoản kênh của khoa mã hóa bằng `CHANNEL_SECRET_KEY`. Terraform chỉ đọc tên secret.
- **Đầu vào không tin cậy.** Nội dung issue form đi vào workflow qua biến môi trường. Sự kiện gửi tới Delivery Service phải có chữ ký HMAC. Hỏi đáp công khai giới hạn 5 lần/phút mỗi IP.
- **Quyền tối thiểu.** Mỗi workflow khai báo `permissions:`; checkout không giữ token khi không cần push; `main` chỉ đổi qua PR có `ci-ok`; khóa API giới hạn theo khoa.
- **Chuỗi cung ứng.** Action ghim theo SHA, Dependabot có thời gian chờ 7 ngày, Trivy quét image.
- **Chạy nhiều bản.** Chưa hỗ trợ: khóa git và giới hạn tốc độ của cổng web nằm trong bộ nhớ một tiến trình.

## 9. Lộ trình

1. **Đã có:** soạn và duyệt trên cổng web, Release API, phát hành có ký và rollback, phân phối theo đăng ký có chịu tải, đối soát đích.
2. **Trước bảo vệ:** trang trạng thái phát hành theo phiên bản × kênh; thêm/bỏ môn, sửa tín chỉ và tiên quyết, tải Excel lên cổng web (đều là `ops`, ADR 0022); đo KPI có baseline và SUS.
3. **Sau:** hẹn giờ phát hành; giới hạn tốc độ và khóa của cổng web trong Redis/Postgres để chạy nhiều bản; thử sao lưu và khôi phục; Grafana và cảnh báo; triển khai lên một máy chủ cloud.
4. **Khi nhiều khoa, nhiều trường dùng:** workflow dùng lại được và repo mẫu; bộ luật thành artifact có phiên bản; SSO.
