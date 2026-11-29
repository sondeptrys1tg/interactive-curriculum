# Kiến trúc giải pháp

Tài liệu này mô tả hệ thống phát hành chương trình đào tạo theo góc nhìn kiến trúc: ai dùng, gồm những khối nào, một lần phát hành chạy ra sao, chạy ở đâu, và hệ thống phải đạt những thuộc tính chất lượng nào. Lý do của từng lựa chọn nằm ở [adr/](adr/).

Trạng thái: 20/11/2026. Phần đánh dấu *(dự kiến)* chưa làm.

## 1. Yếu tố dẫn dắt

**Vấn đề.** Chương trình đào tạo hiện được sửa trong Word/PDF, kiểm tra bằng mắt, gửi thông báo cho tất cả mọi người. Lỗi tiên quyết hoặc tín chỉ lọt ra ngoài, sinh viên không biết thay đổi nào liên quan đến mình.

**Bên liên quan.**

| Bên | Cần gì |
|---|---|
| Phòng đào tạo, khoa | Sửa chương trình mà không cần biết Git; biết trước một thay đổi ảnh hưởng ai |
| Giảng viên | Biết môn mình dạy có đổi đề cương hoặc kỳ học không |
| Sinh viên | Chỉ nhận tin khi thay đổi liên quan đến mình; xem chương trình mới nhất ở một chỗ |
| Nhóm Dev, AI | Dữ liệu môn học và luật kiểm tra dùng lại được, không tự nhập |
| Giáo viên hướng dẫn, hội đồng | Bằng chứng đo được rằng giải pháp tốt hơn quy trình cũ |

**Ràng buộc.** Nhóm 3 sinh viên; chi phí gần 0 (GitHub Free/Pro, gói miễn phí, credit sinh viên); không có SSO hay API của hệ thống trường; dữ liệu sinh viên là dữ liệu cá nhân.

**Thuộc tính chất lượng ưu tiên** (từ cao xuống): đúng đắn của dữ liệu, truy vết được, tin cậy khi gửi tin, dễ dùng cho người không biết Git, chi phí, bảo mật dữ liệu cá nhân.

## 2. Ngữ cảnh (C4 mức 1)

```mermaid
flowchart TB
  staff["Phòng đào tạo, khoa<br/>(không dùng Git)"]
  devops["DevOps<br/>(dùng Git)"]
  student["Sinh viên"]
  teacher["Giảng viên"]
  sys["Hệ thống phát hành<br/>chương trình đào tạo"]
  gh["GitHub<br/>(repo, Actions, Pages)"]
  chat["Teams, Telegram"]
  mail["Máy chủ SMTP"]
  web["Web kế hoạch học<br/>(Dev, dự kiến)"]
  faculty["Trang khoa, Moodle"]

  staff -- "issue form" --> sys
  devops -- "PR" --> sys
  sys -- "chạy trên" --- gh
  sys -- "tin chung" --> chat
  sys -- "email riêng" --> mail --> student & teacher
  student -- "xem web, PDF" --> sys
  web -- "đọc JSON" --> sys
  faculty -- "đọc RSS, iframe" --> sys
```

## 3. Các khối (C4 mức 2)

```mermaid
flowchart LR
  subgraph repo["Repo GitHub"]
    data[("curriculum/data<br/>YAML: 4 ngành,<br/>danh mục môn")]
    forms["Issue forms"]
    req["curriculum-requests<br/>apply_request.py"]
    ci["ci.yml<br/>validate.py + Rego,<br/>impact.py"]
    tag["curriculum-autotag"]
    pub["curriculum-publish<br/>build, deploy, release,<br/>notify"]
    tf["terraform-github<br/>cấu hình repo"]
  end
  pages[("GitHub Pages<br/>HTML, JSON, PDF,<br/>RSS, báo cáo")]
  rel[("GitHub Releases")]
  hcp[("HCP Terraform<br/>state")]
  subgraph delivery["services/delivery (Compose)"]
    api["API FastAPI<br/>CloudEvents + HMAC"]
    pg[("Postgres<br/>outbox, subscribers")]
    relay["Relay"]
    rs[("Redis Streams<br/>mỗi kênh 1 stream")]
    wk["Worker email,<br/>telegram, teams"]
  end

  forms --> req --> data
  data --> ci --> tag --> pub
  pub --> pages & rel
  pub -- "dự phòng: notify.py gửi thẳng" --> ext["Teams, Telegram, SMTP"]
  pub -- "có DELIVERY_URL: send_event.py" --> api
  api --> pg --> relay --> rs --> wk --> ext
  tf --> hcp
```

| Khối | Công nghệ | Trách nhiệm |
|---|---|---|
| Dữ liệu curriculum | YAML + JSON Schema | Nguồn sự thật duy nhất; mỗi ngành có `version`, đổi version là phát hành |
| Luật kiểm tra | Python (`validate.py`) và Rego (`policy/curriculum.rego`) | Hai bản cài đặt cùng một bộ luật, CI so kết quả; Rego để sau này chạy trong trình duyệt (WASM) và backend |
| Đánh giá tác động | `impact.py`, `diff.py`, `bundle.py compare` | Môn bị kéo theo qua chuỗi tiên quyết, sinh viên trực tiếp/gián tiếp, mức rủi ro |
| Cổng cho người không biết Git | Issue forms + `apply_request.py`; file Excel + `excel.py` | Biến form thành PR có kiểm tra, không ai sửa YAML bằng tay; bên ngoài gửi cả phiên bản bằng Excel để xem báo cáo trước |
| Phát hành | GitHub Actions, Pages, Releases | Xuất JSON, HTML, PDF, tin tức, RSS, báo cáo; chỉ deploy từ tag hợp lệ |
| Thông báo | `send_notifications.sh`, `notify.py` | Gửi qua dịch vụ khi có `DELIVERY_URL`, chờ kết quả theo kênh; dịch vụ không nhận thì `notify.py` gửi thẳng từ runner (không nhật ký bền) |
| Dịch vụ gửi tin | FastAPI, Postgres, Redis Streams | Outbox chống trùng, thử lại, hàng chết, tự quản lý đăng ký, `/metrics` |
| Cấu hình nền tảng | Terraform (`integrations/github`), HCP Terraform | Ruleset, Pages, environment, quyền token dưới dạng code, phát hiện drift |
| Web, AI | Node.js, FastAPI (khung mẫu) | Nhóm Dev và AI; ghép qua `contracts/ai-api.yaml` và JSON trên Pages |

## 4. Một lần phát hành chạy thế nào

```mermaid
sequenceDiagram
  actor U as Phòng đào tạo
  participant I as Issue form
  participant B as Bot (Actions)
  participant C as CI
  participant M as main
  participant P as Publish
  participant G as Pages / Release
  participant N as Kênh thông báo
  U->>I: Điền "đổi kỳ học" cho IT013IU
  I->>B: issue opened (nhãn yeu-cau-curriculum)
  B->>M: mở PR yeu-cau/<n>
  B->>C: workflow_dispatch (token của Actions không tự kích CI)
  C-->>B: ci-ok + comment tác động (môn kéo theo, SV ảnh hưởng, rủi ro)
  U->>M: Merge (ruleset: qua PR, ci-ok xanh)
  M->>P: autotag cs-<phiên bản mới>, dispatch publish
  P->>P: build: validate, changelog, impact, export, report, news, PDF
  P->>G: deploy Pages (environment chỉ nhận tag *-*.*), ghi Release
  P->>N: Teams, Telegram, email từng người bị ảnh hưởng
```

Nếu CI đỏ, PR không merge được và bot ghi lỗi; không có gì được phát hành. Nếu bước gửi tin lỗi, trang Pages vẫn đã lên; hiện tại phải chạy lại job `notify` bằng tay, khi dùng dịch vụ gửi tin thì chỉ gửi lại tin chưa thành công. Nếu LMS sập, phát hành vẫn thành công; worker `sync` của dịch vụ gửi tin đưa LMS về đúng phiên bản khi nó sống lại ([ADR 0012](adr/0012-dong-bo-va-doi-soat.md)).

## 5. Triển khai

| Thành phần | Hiện tại | Dự kiến |
|---|---|---|
| Kiểm tra, phát hành | Runner GitHub-hosted | Giữ nguyên |
| Trang web, dữ liệu | GitHub Pages | Giữ nguyên |
| Dịch vụ gửi tin | 1 máy Azure for Students (B1s, Ubuntu 24.04): Terraform tạo máy, Ansible cài Docker, Compose, Caddy HTTPS; CI chạy cùng playbook trên runner ([ADR 0011](adr/0011-delivery-service-tren-azure.md)) | Giữ nguyên |
| Quan sát | Log của Actions, step summary | Prometheus, Grafana, OpenTelemetry trên cùng VPS |
| State hạ tầng | HCP Terraform, workspace `interactive-curriculum-github` và `interactive-curriculum-azure` | Giữ nguyên |
| Image | GHCR (web, ai, `delivery` theo commit), quét Trivy | Giữ nguyên |

Kubernetes không dùng: một máy chạy Compose đủ cho vài nghìn tin mỗi lần phát hành (xem [ADR 0008](adr/0008-chua-dung-kubernetes.md)).

## 6. Kịch bản thuộc tính chất lượng

Mỗi kịch bản viết theo dạng: tác nhân, tình huống, phản ứng mong muốn, thước đo. Cột cuối ghi bằng chứng đã có hoặc thí nghiệm sẽ làm.

| # | Thuộc tính | Kịch bản | Thước đo | Bằng chứng |
|---|---|---|---|---|
| Q1 | Đúng đắn | Người sửa đặt môn trước môn tiên quyết của nó | CI đỏ, PR không merge được | Thí nghiệm tiêm lỗi: 874/874 dữ liệu sai bị bắt, 0/111 báo nhầm (`curriculum/experiments/fault-injection`) |
| Q2 | Đúng đắn | Hai bản luật Python và Rego cho kết quả khác nhau | CI đỏ ở bước so sánh | 985/985 trường hợp khớp |
| Q3 | Truy vết | Hỏi "ai đổi kỳ của IT013IU, khi nào, vì sao" | Trả lời được từ Git trong 1 phút | Issue, PR, tag, Release liên kết với nhau |
| Q4 | Tin cậy gửi tin | Worker bị giết giữa lúc gửi 205 tin | 0 tin mất, 0 tin trùng | Test e2e trong CI |
| Q5 | Tin cậy gửi tin | SMTP sập 30 phút khi phát hành cho 5000 sinh viên | 100% tin đến trong 60 phút sau khi SMTP lên lại, 0 trùng | *(dự kiến)* thí nghiệm trên VPS |
| Q6 | Hiệu năng | Phát hành cho 5000 sinh viên | 99% tin đến trong 10 phút (SLO) | *(dự kiến)* k6 trên VPS |
| Q7 | Dễ dùng | Người không biết Git đổi kỳ học của một môn | Xong bằng 1 form, không cần hỏi DevOps | Đã thử 15/11 (`cs-2026.5`); *(dự kiến)* thử với 2-3 người |
| Q8 | Đúng người nhận | Đổi 2 môn của CS | Chỉ sinh viên và giảng viên liên quan nhận email | `cs-2026.2`: chỉ SV001 trực tiếp, SV002 gián tiếp |
| Q9 | Cấu hình | Ai đó sửa tay ruleset trên web | Phát hiện trong 7 ngày, mở issue | Drift check thứ Hai |
| Q10 | Bảo mật | Ai đó gửi sự kiện giả vào dịch vụ gửi tin | Bị từ chối 401 | Test chữ ký HMAC |
| Q11 | Đồng bộ | LMS sập đúng lúc phát hành, sau đó có người sửa tay LMS | Không rollback; LMS tự khớp khi sống lại; lệch do sửa tay được sửa trong một chu kỳ kiểm tra | `tests/sync_e2e.py` trong CI: khớp 3 giây sau khi sống lại, đẩy đúng 1 lần ([ADR 0012](adr/0012-dong-bo-va-doi-soat.md)) |
| Q12 | Đồng bộ | Website WordPress của trường sập lúc phát hành, hoặc có người xóa bài, đưa trang về bản cũ | Thông báo vẫn gửi; trong 3 giờ website có lại bài, PDF, trang đúng bản; sửa tay đúng phiên bản thì báo issue, không ghi đè | Job `publish-e2e` của CI: xóa trang và PDF, sửa tay, trang bản cũ, thùng rác, tắt website ([ADR 0013](adr/0013-doi-soat-wordpress.md)) |

## 7. Vấn đề xuyên suốt

- **Dữ liệu cá nhân.** `curriculum/subscribers.yaml` vẫn nằm trong Git. Hướng xử lý: chuyển vào Postgres của dịch vụ gửi tin (đã có API `POST /subscribers/import`), hoặc mã hóa bằng SOPS. Bài tin và trang Pages không chứa email (CI kiểm tra).
- **Bí mật.** Mọi token nằm trong GitHub Secrets; Terraform chỉ đọc **tên** secret. PAT của Terraform là fine-grained, chỉ một repo.
- **Đầu vào không tin cậy.** Nội dung issue form đi vào workflow qua biến môi trường, không ghép thẳng vào lệnh shell. Sự kiện gửi tới dịch vụ phải có chữ ký HMAC.
- **Quyền tối thiểu.** Mỗi workflow khai báo `permissions:` riêng; `main` chỉ đổi qua PR có `ci-ok`.
- **Chuỗi cung ứng.** Dependabot gom PR theo tuần; Trivy quét image; phiên bản action và image được ghim.

## 8. Lộ trình tiến hóa

1. **Bây giờ:** mọi thứ trên GitHub, chi phí 0.
2. **Kế tiếp:** publish gọi dịch vụ gửi tin (có đường lùi gửi thẳng) và dịch vụ chạy trên 1 máy Azure tạo bằng Terraform + Ansible (đã có code); Grafana và SLO; số liệu kiểu DORA cho phát hành.
3. **Khi nhiều khoa dùng:** workflow dùng lại được (reusable workflow) và repo mẫu cho mỗi khoa; bộ luật thành artifact có phiên bản; API đọc dữ liệu có phiên bản cho web.
4. **Chỉ khi cần nhiều máy:** cân nhắc Kubernetes và GitOps.
