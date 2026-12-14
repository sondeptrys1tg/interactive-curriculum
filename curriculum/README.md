# Curriculum-as-Code (bản khởi đầu)

Đây là bộ khung để quản lý chương trình đào tạo IT, CS, DS dưới dạng file có version. Bộ khung cũng tự kiểm tra curriculum trong CI trước khi publish. Bạn có thể làm phần này trước khi có app: sau này app kéo thả chỉ cần đọc và ghi đúng các file YAML ở đây.

> Dữ liệu trong `data/` lấy từ **HCMIU SCSE Handbook 2026-2027** (khóa K26): lộ trình đầy đủ, danh sách tự chọn và quy định tín chỉ của 4 chương trình. Quan hệ môn và tín chỉ lý thuyết/thực hành đọc từ sơ đồ ảnh (tr. 15, 20, 25, 29), nên mọi quan hệ trong `relations` đang đánh dấu `verified: false` chờ người đối chiếu. Xem mục "Còn thiếu" bên dưới.

## Cấu trúc

```
schema/catalog.schema.json    định dạng danh mục môn (JSON Schema)
schema/program.schema.json    định dạng chương trình của một ngành
data/catalog.yaml             danh mục môn dùng chung: mỗi môn khai báo 1 lần
data/programs/cs.yaml         Computer Science (130 tín chỉ)
data/programs/ce.yaml         IT - Computer Engineering (150 tín chỉ)
data/programs/ne.yaml         IT - Networking Engineering (150 tín chỉ)
data/programs/ds.yaml         Data Science (128 tín chỉ)
data/course-details.yaml      ĐỀ CƯƠNG TỪNG MÔN (mô tả, mục tiêu, CLO, nội dung, đánh giá, tài liệu) để in vào PDF; tự sửa ở đây
examples/broken/              ví dụ cố tình sai để demo CI chặn publish
tools/validate.py             kiểm tra toàn bộ dữ liệu
tools/diff.py                 so sánh 2 phiên bản để ra changelog và danh sách môn bị ảnh hưởng
tools/impact.py               đánh giá tác động của thay đổi: môn bị kéo theo, tín chỉ, lỗi mới, sinh viên, mức rủi ro
policy/curriculum.rego        cùng bộ luật với validate.py, viết bằng Rego (Open Policy Agent) để dùng chung cho CI, backend, trình duyệt
tools/policy_check.py         chạy bộ luật Rego, cùng đầu vào và định dạng với validate.py; --compare để so hai bản
tools/report.py               báo cáo thay đổi mỗi lần phát hành: trang web, JSON, GitHub Release notes
tools/fault_injection.py      thí nghiệm tiêm lỗi: đo tỉ lệ bắt lỗi, báo nhầm, độ khớp Python ↔ Rego
tools/export.py               build trang web + JSON để deploy lên GitHub Pages
tools/bundle.py               gói JSON một ngành (các bên gửi): kiểm tra, build PDF, so sánh hai phiên bản
tools/excel.py                file Excel mẫu ↔ gói JSON cho người không viết code; lỗi báo theo sheet và dòng
bundles/                      gói JSON các bên gửi (<ngành>-<phiên bản>.json), xem bundles/README.md
tools/apply_request.py        áp dụng yêu cầu gửi qua form GitHub Issue (người không dùng Git)
tools/import_syllabus.py      nạp đề cương môn từ Program Specification của khoa (bản văn bản của PDF)
tools/handbook.py             tài liệu chương trình theo mẫu Program Specification, mỗi môn một trang COURSE SYLLABUS
tools/pdf.py                  in tài liệu và báo cáo thay đổi ra PDF bằng Chrome headless
tools/news.py                 tin tức mỗi lần phát hành trên Pages, RSS, JSON Feed, khung nhúng cho website khác
tools/release_manifest.py     manifest SHA-256 của mọi file trên trang (ký bằng Sigstore khi publish); check để so lại
tools/verify_deploy.py        kiểm tra trang thật sau deploy: đúng bản, từng file khớp manifest, không lộ email
tools/wordpress.py            đăng bài viết + PDF + trang chương trình lên website WordPress (REST API), tùy chọn
tools/notify.py               gửi thông báo Teams, Telegram, Zalo, email cho sinh viên bị ảnh hưởng
tools/send_notifications.sh   bước gửi của publish: qua Delivery Service nếu có DELIVERY_URL, không thì notify.py
subscribers.yaml              người nhận thông báo (giả lập)
```

Danh mục môn tách khỏi chương trình ngành. Nhờ vậy các ngành được "thống nhất": IT013IU là cùng một môn ở cả CS, CE, NE và DS. Quan hệ giữa các môn thì ghi trong từng file ngành (`relations`), vì handbook vẽ sơ đồ riêng cho từng ngành và chúng không giống nhau (ví dụ DS học MA036IU mà không học MA003IU). Quan hệ đúng cho mọi ngành vẫn có thể ghi thẳng trong danh mục (`prerequisites`, `previous`, `corequisites`).

Tên file ngành chính là tiền tố của tag publish: `cs.yaml` ứng với tag `cs-2026.1`, `ce.yaml` với `ce-2026.1`.

## Định dạng một chương trình

- `terms`: lộ trình chuẩn theo thứ tự thời gian. Kỳ hè là một term có `kind: summer`. `label` giữ tên trong handbook (`Year 3. Sem 3`). Kỳ được phép dưới 14 tín chỉ (năm cuối, thực tập) ghi lý do trong `min_exempt`; kỳ cuối cùng luôn được miễn.
- Chỗ trống tự chọn nằm ngay trong `courses`: `{ slot: major, label: Elective 1, credits: 4 }`. `slot` trỏ tới một nhóm trong `electives`.
- `electives`: `kind: list` (chọn trong danh sách) hoặc `kind: free` (bất kỳ môn nào của IU). `allow_free_elective: true` khi danh sách có dòng "Free elective".
- `relations`: `{ from, to, type, source, verified }`, với `type` là `prerequisite` (phải đạt `from`), `previous` (học `from` trước, không cần đạt) hoặc `corequisite` (cùng kỳ hoặc trước).
- `rules`: `min_credits_per_term` 14, `max_credits_per_term` 24, `max_credits_summer` 12 (tr. 35), `total_credits` không tính Giáo dục thể chất, `thesis` là điều kiện tích lũy tín chỉ trước kỳ làm luận văn (tr. 36).
- Môn Giáo dục thể chất có `counts_toward_total: false` trong danh mục, nên không tính vào tín chỉ kỳ và tổng (bảng handbook ghi "17+3").

## Chạy thử

```bash
pip install -r requirements.txt
python tools/validate.py --data data              # 0 lỗi, 4 cảnh báo (quan hệ chưa đối chiếu, mỗi ngành 1)
python tools/validate.py --data examples/broken   # 7 lỗi, mã thoát 1
```

Có 3 định dạng đầu ra: `--format text` (mặc định), `--format github` (lỗi hiện ngay trên file trong Pull Request) và `--format json` (để app hiển thị bình luận cho giáo vụ hoặc sinh viên).

## Những gì được kiểm tra

| Quy tắc | Mức | Ý nghĩa |
|---|---|---|
| `schema` | lỗi | File sai định dạng (thiếu trường, sai kiểu, mã môn sai mẫu) |
| `duplicate-course` | lỗi | Mã môn bị khai báo 2 lần trong danh mục |
| `unknown-course` | lỗi | Tham chiếu mã môn không tồn tại |
| `self-reference` | lỗi | Môn tự làm tiên quyết của chính nó |
| `prerequisite-cycle` | lỗi | Tiên quyết bị vòng lặp, in ra đường vòng (ví dụ IT201 → CS301 → IT201) |
| `duplicate-in-program` | lỗi | Một môn xuất hiện ở 2 kỳ |
| `term-credits` | lỗi | Tín chỉ của kỳ chính ngoài khoảng 14-24 (trừ kỳ cuối và `min_exempt`), kỳ hè vượt 12 |
| `credit-split` | lỗi | Lý thuyết + thực hành khác tổng tín chỉ |
| `unknown-elective-group` | lỗi | Chỗ trống tự chọn trỏ tới nhóm chưa khai báo |
| `thesis` | lỗi | Tín chỉ tích lũy trước kỳ luận văn chưa đủ ngưỡng |
| `prerequisite-order` | lỗi | Môn được xếp cùng kỳ hoặc trước môn tiên quyết (hoặc môn `previous`) của nó |
| `missing-prerequisite` | lỗi | Môn tiên quyết không có trong chương trình |
| `corequisite` | lỗi | Môn song hành bị xếp ở kỳ sau |
| `elective-credits` | lỗi | Nhóm tự chọn không đủ tín chỉ cho các chỗ trống trong lộ trình |
| `total-credits` | lỗi | Tổng tín chỉ của lộ trình (môn bắt buộc + chỗ trống tự chọn) khác quy định |
| `elective-overlap` | cảnh báo | Môn tự chọn trùng với môn bắt buộc |
| `elective-prerequisite` | cảnh báo | Môn tự chọn cần tiên quyết mà chương trình chưa dạy trước chỗ trống đầu tiên |
| `elective-unused` | cảnh báo | Nhóm tự chọn không có chỗ trống nào trong lộ trình |
| `relation-unverified` | cảnh báo | Còn quan hệ đọc từ sơ đồ ảnh chưa được người đối chiếu |

Nên dùng **chung** các quy tắc này cho app, để app kiểm tra ngay khi sinh viên kéo thả kế hoạch cá nhân. Nếu backend viết bằng TypeScript, hãy port sang TypeScript và cho CI gọi cùng thư viện đó, để chỉ có một nguồn sự thật.

## Policy-as-Code (Rego)

`policy/curriculum.rego` chứa cùng các luật với `validate.py`, viết bằng Rego, ngôn ngữ của [Open Policy Agent](https://www.openpolicyagent.org/). Bộ luật tách khỏi code ứng dụng nên một bản chạy được ở cả ba nơi: CI (`opa eval`), backend (OPA server) và trình duyệt (biên dịch sang WebAssembly bằng `opa build -t wasm`). Kiểm tra cấu trúc vẫn do JSON Schema làm trước.

```bash
opa test policy/ -v                                   # 21 test, mỗi luật ít nhất một test
python tools/policy_check.py --data data              # như validate.py, nhưng chạy bằng Rego
python tools/policy_check.py --data data --compare    # so hai bản luật, lệch thì mã thoát 2
```

CI chạy cả ba lệnh trên. Khi sửa một luật, cần sửa ở cả `validate.py` lẫn `curriculum.rego`, nếu không bước so sánh sẽ đỏ. Sau khi web và backend chuyển sang dùng bản Rego thì có thể bỏ `validate.py`.

Thí nghiệm tiêm lỗi nằm ở [experiments/fault-injection](experiments/fault-injection/README.md).

## So sánh phiên bản

```bash
git show cs-2026.1:data/programs/cs.yaml > /tmp/old.yaml   # chạy trong thư mục curriculum/
git show cs-2026.1:data/catalog.yaml     > /tmp/old-catalog.yaml
python tools/diff.py /tmp/old.yaml data/programs/cs.yaml \
  --catalog-old /tmp/old-catalog.yaml --catalog-new data/catalog.yaml
# CS 2026.1 → 2026.2
# - Chuyển IT092IU từ kỳ 6 sang kỳ 5
```

Với `--format json`, script trả thêm `affected_courses`. Đây là danh sách mã môn bị thay đổi, dùng để lọc ra những sinh viên có môn đó trong kế hoạch và chỉ gửi email cho họ.

### Đánh giá tác động

`diff.py` cho biết cái gì đổi; `impact.py` cho biết đổi như vậy ảnh hưởng tới đâu. Script đọc bản cũ trực tiếp từ git (tag hoặc nhánh) nên không cần tạo file tạm:

```bash
python tools/impact.py --base cs-2026.1 --program cs   # chạy trong thư mục curriculum/
# CS 2026.1 → 2026.2: rủi ro trung bình
# Lý do: 1 môn khác phụ thuộc vào môn bị đổi; 1 sinh viên bị ảnh hưởng gián tiếp.
# - Chuyển IT013IU từ kỳ 3 sang kỳ 4
# - Chuyển IT089IU từ kỳ 4 sang kỳ 3
# Môn bị kéo theo: IT017IU (kỳ 6)
# Sinh viên: 1 trực tiếp, 1 gián tiếp
```

Báo cáo gồm:

- **Môn bị kéo theo:** đi theo đồ thị quan hệ (tiên quyết, học trước, song hành) của cả bản cũ và bản mới để tìm mọi môn cần, trực tiếp hay gián tiếp, môn vừa đổi.
- **Tín chỉ từng kỳ** trước và sau, chỉ liệt kê kỳ có thay đổi.
- **Lỗi và cảnh báo mới / đã sửa:** chạy luật của `validate.py` trên cả hai bản rồi so sánh.
- **Sinh viên** trong `subscribers.yaml`: trực tiếp (có môn bị đổi trong kế hoạch) và gián tiếp (có môn bị kéo theo).
- **Mức rủi ro:** *cao* khi có lỗi mới, bỏ môn hoặc đổi quy định tín chỉ; *trung bình* khi đổi quan hệ tiên quyết, có môn bị kéo theo hoặc có sinh viên bị ảnh hưởng gián tiếp; *thấp* khi chỉ đổi những môn không môn nào phụ thuộc.

Trên mỗi PR sửa curriculum, CI so với nhánh gốc và đăng báo cáo thành một comment (sửa lại comment cũ ở mỗi lần push). Khi publish, báo cáo nằm trong trang tóm tắt của lần chạy và trong `impact.json`.

### Báo cáo thay đổi

Mỗi lần gắn tag, `tools/report.py` viết một **báo cáo phát hành** so với tag trước của cùng ngành: mức rủi ro và lý do, các chỉ số (số thay đổi, môn bị đổi, môn bị kéo theo, số sinh viên trực tiếp/gián tiếp, lỗi khi kiểm tra), bảng thay đổi trước/sau, môn bị kéo theo và tín chỉ từng kỳ. Báo cáo được đăng ở ba nơi:

- **Trang Pages:** `reports/<tag>.html` và `reports/index.html` (lịch sử mọi lần phát hành, có link từ trang chủ). Trang công khai chỉ ghi số sinh viên, không ghi tên.
- **JSON:** `reports/<tag>.json` cho app hoặc hệ thống khác đọc.
- **GitHub Release** của tag: nội dung báo cáo dạng Markdown. Nếu Release đã có sẵn nội dung do người viết thì phần đó được giữ ở đầu, báo cáo nằm dưới dấu `<!-- curriculum-report -->`.

Mỗi lần build đều dựng lại báo cáo của mọi tag từ git, nên báo cáo cũ không mất khi Pages deploy lại. Tag có tên không khớp `version` trong file (ví dụ gõ nhầm năm) bị bỏ qua.

```bash
python tools/report.py --out site                                         # mọi tag
python tools/report.py --out site --tag cs-2026.3 --release-notes notes.md  # thêm release notes của một tag
```

## Luồng publish trong CI

1. Giáo vụ sửa curriculum → mở Pull Request → job `curriculum` trong `.github/workflows/ci.yml` chạy `validate.py`, comment đánh giá tác động lên PR, build thử trang web và chạy thử `notify.py --dry-run`. Có lỗi thì `ci-ok` đỏ và không merge được.
2. Muốn phát hành thì tăng `version` trong file ngành qua một PR. Khi PR đó được merge, `.github/workflows/curriculum-autotag.yml` **tự gắn tag** `<ngành>-<phiên bản>` (ví dụ `cs-2026.5`) đúng commit trên main rồi chạy publish. Không gắn tag bằng tay nữa. `.github/workflows/curriculum-publish.yml` sẽ:
   - kiểm tra tag khớp `version` trong `data/programs/<ngành>.yaml`, validate lại;
   - so sánh với tag trước của cùng ngành, ghi changelog và đánh giá tác động vào trang tóm tắt của lần chạy, lưu `changes.json` và `impact.json`;
   - `tools/export.py` build trang web và JSON cho cả 4 ngành, deploy lên **GitHub Pages**;
   - `tools/handbook.py` + `tools/pdf.py` xuất **PDF diễn giải từng môn** (`pdf/<ngành>.pdf` trên Pages) và PDF báo cáo thay đổi, cả hai được đính kèm vào **GitHub Release** của tag;
   - `tools/news.py` viết **bài tin** của phiên bản trên Pages (`tin-tuc/<tag>.html`: tóm tắt thay đổi, số sinh viên bị ảnh hưởng, lộ trình, nút tải PDF), cùng **RSS** (`feed.xml`, `feed-<ngành>.xml`), **JSON Feed** (`news.json`) và **khung nhúng** (`embed.html`, `embed-<ngành>.html`) để website khác lấy tin, xem mục "Tin tức và nhúng vào website khác";
   - (tùy chọn) `tools/wordpress.py` đăng bài viết lên **WordPress** nếu có secret `WP_*`, tải PDF vào Media và cập nhật trang cố định `chuong-trinh-<ngành>`;
   - `tools/send_notifications.sh` gửi qua **Delivery Service** nếu có biến repo `DELIVERY_URL` (cùng secret `DELIVERY_SECRET`, `DELIVERY_ADMIN_TOKEN`), chờ dịch vụ gửi xong và ghi số tin đã gửi, thất bại theo kênh vào Summary; chạy lại cùng tag không gửi trùng. Không có `DELIVERY_URL`, hoặc dịch vụ không nhận, thì gửi thẳng bằng `tools/notify.py` như dưới đây ([ADR 0010](../docs/adr/0010-publish-gui-qua-delivery-service.md)). Zalo luôn gửi thẳng;
   - `tools/notify.py` gửi tin tóm tắt (kèm link bài viết WordPress, không có thì link bài tin trên Pages, và PDF) vào **MS Teams**, **Telegram**, **Zalo**, và **email riêng theo từng người** (danh sách trong `subscribers.yaml`). Mỗi email chỉ ghi những thay đổi liên quan tới người nhận:
     - **sinh viên** có môn bị đổi trong kế hoạch học, hoặc có môn bị kéo theo (môn cần một môn vừa bị đổi);
     - **giảng viên** (`teachers`, kèm các môn đang phụ trách) có môn bị đổi kỳ, đổi quan hệ, bị kéo theo, hoặc đổi đề cương.

     Thông tin môn bị kéo theo và đề cương đổi lấy từ `bundle.py compare tag:<tag trước> tag:<tag này>`.

   Trước khi gửi bất cứ thông báo nào, publish còn **kiểm tra bản phát hành** ([ADR 0009](../docs/adr/0009-phat-hanh-ky-va-tu-rollback.md)):
   - `tools/release_manifest.py` ghi SHA-256 của mọi file vào `release-manifest.json`, manifest được ký bằng Sigstore (danh tính là workflow publish trên đúng tag); trang đã build, manifest và chữ ký được đính vào GitHub Release;
   - sau deploy, `tools/verify_deploy.py` đọc lại trang thật: đúng bản vừa ký, từng file khớp SHA-256, `<ngành>.json` đúng phiên bản, PDF là PDF, không có email;
   - sai thì không gửi thông báo, Release bị đánh dấu lỗi (pre-release), mở issue "Sự cố phát hành <tag>" và `curriculum-rollback.yml` tự deploy lại **bản tốt gần nhất** từ Release (kiểm tra chữ ký và từng file trước khi deploy, kiểm tra lại trang sau đó), rồi ghi thời gian khôi phục vào issue.

   Thử lỗi: **Actions → Curriculum publish → Run workflow**, chọn một tag ở "Use workflow from", chọn `hong-file`. Trang bị làm hỏng một file sau khi ký, kiểm tra sau deploy bắt được, không thông báo nào được gửi và trang tự về bản tốt. Sau đó chạy lại cùng tag với `khong` để đưa bản đó trở lại. Rollback bấm tay: **Actions → Curriculum rollback → Run workflow**.

   Người ngoài tự kiểm tra một file: tải `release-manifest.json` trên Pages (hoặc `<tag>.manifest.json` trên Release), so SHA-256 của file mình cầm với dòng tương ứng; kiểm tra chữ ký bằng `python -m sigstore verify github --bundle <tag>.manifest.sigstore.json --cert-identity https://github.com/<chủ repo>/<repo>/.github/workflows/curriculum-publish.yml@refs/tags/<tag> --repository <chủ repo>/<repo> <tag>.manifest.json`.

Vẫn gắn tag tay được, ví dụ khi phát hành lại một phiên bản cũ, nhưng tag phải nằm trên main và khớp `version`. Nếu tag đã có thì auto-tag bỏ qua.

### Tin tức và nhúng vào website khác

Thay cho WordPress, mỗi lần phát hành có một bài tin trên GitHub Pages, không cần secret hay server. Bài cũ được dựng lại từ git mỗi lần build nên không mất. Trang công khai chỉ ghi số sinh viên, không ghi tên hay email.

| File trên Pages | Dùng để |
| --- | --- |
| `tin-tuc/index.html`, `tin-tuc/<tag>.html` | Danh sách bài và từng bài tin. Bài cũ có dòng báo đã có phiên bản mới hơn. |
| `feed.xml`, `feed-<ngành>.xml` | RSS 2.0. Dán link vào block RSS của WordPress, block RSS của Moodle, dịch vụ tự động hóa (Zapier, Make) hoặc app đọc tin. |
| `embed.html`, `embed-<ngành>.html` | 5 bài mới nhất, nền trong suốt, link mở tab mới. Nhúng bằng iframe vào website bất kỳ, kể cả Google Sites. |
| `news.json` | JSON Feed 1.1 cho app web hoặc hệ thống khác. Trường `_curriculum` có ngành, phiên bản, mức ảnh hưởng, số thay đổi, số sinh viên. |

Mã nhúng (trang `tin-tuc/index.html` có sẵn bản đúng địa chỉ để copy):

```html
<iframe src="https://<user>.github.io/<repo>/embed-cs.html" title="Tin tức chương trình đào tạo"
        style="width:100%;height:420px;border:0" loading="lazy"></iframe>
```

CI (`publish-e2e`) kiểm tra RSS đọc được, xếp mới nhất trước, feed từng ngành không lẫn ngành khác, JSON Feed đủ bài, và bài tin không chứa địa chỉ email.

### Các bên gửi sẵn file JSON

Khi dữ liệu do bên khác chuẩn bị (phòng đào tạo, hệ thống khác), họ gửi **một file JSON cho mỗi phiên bản của một ngành** theo định dạng `curriculum-bundle/1` (`schema/bundle.schema.json`). File gồm chương trình, các môn và đề cương từng môn. `tools/bundle.py` đọc file đó và dùng lại đúng các công cụ trong repo:
- `pdf`: chạy validate rồi build PDF chương trình theo mẫu Program Specification, giống hệt bản publish;
- `compare`: viết báo cáo thay đổi giữa hai phiên bản (HTML, PDF, JSON, Markdown). Báo cáo gồm thay đổi lộ trình, môn bị kéo theo, tín chỉ từng kỳ, lỗi mới, sinh viên bị ảnh hưởng và **môn đổi đề cương**. Phiên bản cũ có thể là một file JSON khác hoặc `tag:<tag>` đã phát hành.

Đặt file vào `bundles/` qua giao diện web GitHub (Upload files → PR). Workflow `curriculum-bundles.yml` sẽ build và comment kết quả lên PR; chi tiết xem `bundles/README.md`.

**Người không viết code dùng file Excel** thay cho JSON, theo kiểu IaC: file Excel là bản khai báo của một phiên bản, comment trên PR là bước *plan* (lỗi theo sheet và dòng, PDF, báo cáo thay đổi), merge là lưu phiên bản đã duyệt (chưa ghi vào `data/`, nên chưa tự publish). `tools/excel.py export` tạo file Excel từ dữ liệu hiện tại (mỗi lần publish cũng đăng `xlsx/<ngành>.xlsx` lên Pages), `tools/excel.py to-json` chuyển ngược lại. CI kiểm tra cả 4 ngành chuyển Excel → JSON → Excel không mất dữ liệu.

### Cho người không dùng Git: form trên GitHub

Giáo vụ chỉ cần tài khoản GitHub có quyền trên repo. Vào **Issues → New issue** và chọn một trong ba form (`.github/ISSUE_TEMPLATE/`):

| Form | Bot làm gì |
| --- | --- |
| Sửa đề cương môn | Thay một mục (mô tả, mục tiêu, CLO, nội dung, đánh giá, tài liệu) của một môn trong `course-details.yaml` |
| Chuyển môn sang kỳ khác | Chuyển một môn sang kỳ khác (có thể đổi chỗ với một môn) trong file ngành |
| Phát hành phiên bản | Tăng `version` của ngành (tự tăng hoặc nhập số) |

Workflow `curriculum-requests.yml` chạy `tools/apply_request.py` để sửa file, rồi chạy validate:
- Nếu không hợp lệ (sai mã môn, kỳ thiếu tín chỉ, môn tiên quyết bị đẩy ra sau...), bot trả lời lý do ngay dưới issue. Người gửi bấm **Edit** để sửa issue, bot sẽ thử lại.
- Nếu hợp lệ, bot mở PR `yeu-cau/<số issue>` kèm đánh giá tác động và gọi CI. Người duyệt bấm **Merge** là thay đổi được lưu và issue tự đóng. Với form phát hành, merge xong là auto-tag publish luôn.

Cấu hình một lần: **Settings → Actions → General → Workflow permissions**, tick *Allow GitHub Actions to create and approve pull requests*. PR do bot tạo không tự chạy CI, nên bot gọi CI bằng `workflow_dispatch` để có check `ci-ok`.

Ví dụ nội dung form nằm ở `examples/requests/`. CI chạy cả bốn ví dụ: ba ví dụ phải được áp dụng, `doi-ky-sai.md` phải bị chặn.

### Cấu hình một lần

- **GitHub Pages:** Settings → Pages → Source: *GitHub Actions*. Repo private cần GitHub Pro (có trong GitHub Student Pack), không thì để repo public.
- **Secrets** (Settings → Secrets and variables → Actions). Kênh nào thiếu secret thì bị bỏ qua, publish vẫn chạy:

| Kênh | Secret | Lấy ở đâu |
|---|---|---|
| MS Teams | `TEAMS_WEBHOOK_URL` | Trong kênh Teams: … → Workflows → "Post to a channel when a webhook request is received" |
| Telegram | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Tạo bot với @BotFather, thêm bot vào nhóm, lấy chat id của nhóm |
| Email | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM` | Ví dụ Gmail: `smtp.gmail.com`, `587`, địa chỉ Gmail, App Password. Cổng phải là 587 (STARTTLS): runner GitHub chặn cổng 25, còn 465 dùng giao thức khác. |
| WordPress | `WP_URL`, `WP_USER`, `WP_APP_PASSWORD` (biến `WP_STATUS=draft` nếu muốn khoa duyệt trước) | Tạo tài khoản quyền Editor cho hệ thống, vào Users → Profile → Application Passwords. Website phải chạy https (hoặc khai báo môi trường `local` như bản demo). |
| Zalo | `ZALO_ACCESS_TOKEN`, hoặc `ZALO_APP_ID` + `ZALO_APP_SECRET` + `ZALO_REFRESH_TOKEN` (kèm `GH_SECRETS_TOKEN` để lưu refresh token mới); biến `ZALO_USER_IDS` | Zalo Official Account + ứng dụng trên developers.zalo.me. Chỉ nhắn được cho người đã quan tâm OA và có tương tác gần đây; sinh viên nhận tin riêng khi có `zalo_id` trong `subscribers.yaml`. |

- **Người nhận:** `subscribers.yaml` là dữ liệu giả lập (email `example.com`). **Không ghi email thật vào file này** (CI chặn bằng `scripts/check_pii.py`). Danh sách thật, cùng dạng file, để trong secret `SUBSCRIBERS_YAML`: workflow publish ghi đè file giả khi chạy (ADR 0020).
- **Zalo:** code đã có nhưng mới thử với máy chủ giả lập, chưa thử với Official Account thật.

### Đề cương từng môn (tự sửa)

Nội dung in vào PDF nằm trong `data/course-details.yaml`, mỗi môn một mục theo mã môn:

```yaml
courses:
  IT013IU:
    description: This subject introduces students to basic data structures and algorithms   # Course designation
    objectives: Introduction to data structures and algorithms, ...                          # Course objectives
    outcomes: [Understand basic data structures and algorithms, ...]                         # CLO
    topics: [Arrays, Complexity, Sorting, ...]                                               # Content
    prerequisites_text: Object-Oriented Programming     # ghi nguyên văn từ đề cương, chỉ để hiển thị
    assessment: Short-answer questions                  # Examination forms
    reading: [Goodrich & Tamassia, Data Structures and Algorithms in Java, ...]
    status: official                                    # bỏ dòng này thì PDF ghi "Bản nháp"
    source: Đề cương IT013 (Algorithms and Data Structure), CS Program Specification CS - Full
```

59 môn được nạp từ đề cương trong Program Specification CS (09/2022) và IT (07/2022) bằng:

```bash
python tools/import_syllabus.py "CS Program Specification.txt" "IT Program Specification.txt"
```

36 môn còn lại (phần lớn là môn của DS, môn chính trị, thể chất) chưa có đề cương nên vẫn là bản nháp. Chạy lại công cụ với file đề cương mới thì các mục `status: official` có `source` khác "Đề cương" (do người sửa tay) được giữ nguyên. Quan hệ môn chính thức vẫn lấy từ file ngành (handbook 2026); điều kiện ghi trong đề cương chỉ được in kèm để đối chiếu.

### WordPress chạy ở máy để demo

`infra/compose/wordpress.yml` dựng một website WordPress tại http://localhost:8080 và in ra Application Password cho tài khoản `publisher` (cách dùng ghi ở đầu file). CI job `publish-e2e` dựng đúng website này, đăng bài hai lần và kiểm tra: bài thứ hai cập nhật chứ không tạo trùng, bài có link PDF, file trên Media đúng là PDF. Đổi sang website thật của khoa chỉ cần đổi 3 secret `WP_*`.

### WordPress của trường: cần xin gì, và khi website lỗi

Gửi bộ phận quản trị website của trường:

1. Một tài khoản riêng cho hệ thống, quyền **Editor** (không dùng tài khoản cá nhân).
2. Một **Application Password** của tài khoản đó: Users → Profile → Application Passwords. Website phải chạy https.
3. REST API phải mở: mở `<website>/?rest_route=/` thấy JSON là được. Một số plugin bảo mật (Wordfence, iThemes, Disable REST API) tắt mục này hoặc tắt Application Passwords.

Rồi đặt secret `WP_URL`, `WP_USER`, `WP_APP_PASSWORD`, và nên đặt variable `WP_STATUS=draft` để khoa duyệt bài trước khi đăng. Trường không cấp tài khoản thì website vẫn hiện được tin bằng `feed.xml` (block RSS) hoặc `embed.html` (block Custom HTML, iframe).

**Website lỗi lúc phát hành.** Job `wordpress` của publish đỏ, nhưng thông báo vẫn gửi (link bài trên Pages thay cho link WordPress). Workflow `wordpress-reconcile.yml` chạy mỗi 3 giờ, so website với bản phát hành mới nhất của từng ngành (`tools/wordpress.py --reconcile`, [ADR 0013](../docs/adr/0013-doi-soat-wordpress.md)):

| Website đang | Workflow làm |
|---|---|
| Không trả lời | Ghi vào issue "WordPress lệch so với bản phát hành", 3 giờ sau thử lại |
| Thiếu PDF, bài viết hoặc trang (sập lúc phát hành, có người xóa, bài vào thùng rác) | Đăng lại; nếu bài viết mới có link mới thì trang trỏ sang link đó |
| Trang ghi phiên bản khác bản phát hành mới nhất | Cập nhật trang |
| Bài hoặc trang bị sửa tay nhưng vẫn đúng phiên bản | Chỉ báo vào issue, **không ghi đè**, vì khoa có thể đã sửa chữ khi duyệt. Bấm tay workflow với ô `fix_drift` để ghi đè |

Khớp hết thì issue tự đóng. Workflow không đổi trạng thái nháp/đã đăng của bài đã có. Dữ liệu và báo cáo lấy đúng như lúc phát hành (từ tag), PDF lấy từ GitHub Release; bản bị rollback (pre-release) không được tính là bản mới nhất.

Lưu ý: trang `chuong-trinh-<ngành>` đăng trước khi có workflow này không có dấu phiên bản `data-curriculum-tag`, nên lần đối soát đầu có thể báo "sửa tay". Chạy workflow một lần với `fix_drift` là xong.

### WordPress thật trên VPS

`infra/vps/` dựng WordPress có HTTPS tự động (Caddy + Let's Encrypt) trên một VPS Ubuntu. Không cần mua tên miền vì mặc định dùng `<IP>.sslip.io`. Copy thư mục lên VPS rồi chạy `bash setup.sh` bằng root. Script cài Docker, tạo swap, sinh mật khẩu, tạo tài khoản Editor `publisher` và in ra 3 secret `WP_*` để dán vào GitHub. Chạy lại không mất dữ liệu, nhưng sẽ cấp Application Password mới, nên phải cập nhật lại secret `WP_APP_PASSWORD`.

Chạy thử ở máy, không gửi thật:

```bash
python tools/export.py --data data --out site          # mở site/index.html
python tools/report.py --data data --out site
python tools/handbook.py --data data --out site        # mở site/handbook/cs.html
python tools/pdf.py --data data --site site            # site/pdf/cs.pdf, cần Chrome hoặc Chromium
python tools/news.py --data data --out site             # mở site/tin-tuc/index.html, site/embed.html
python tools/wordpress.py --data data --site site --tag cs-2026.3 --dry-run
python tools/notify.py --program cs --version 2026.1 --subscribers subscribers.yaml --dry-run
```

Trên Windows, nếu `pdf.py` không tự tìm thấy Chrome thì đặt `$env:CHROME = "C:\Program Files\Google\Chrome\Application\chrome.exe"`.

## Còn thiếu

- **Đối chiếu quan hệ môn:** CS 29, CE 19, NE 25, DS 26 quan hệ, tất cả `verified: false`. Nhãn trên mũi tên rất nhỏ (ảnh gốc chỉ 2048 px), nên loại quan hệ được suy từ độ dài nhãn và kiểu nét. Khi đối chiếu xong một quan hệ, đổi thành `verified: true`; cảnh báo `relation-unverified` của ngành đó hết khi không còn quan hệ nào chưa đối chiếu.
- **Sơ đồ mâu thuẫn với lộ trình**, chưa ghi vào dữ liệu: CS có MA003IU → MA033IU (prerequisite) nhưng hai môn cùng kỳ 2; CE và DS có PE015IU → PE016IU nhưng hai môn cùng kỳ 1.
- **DS:** vài mũi tên từ IT069IU, IT079IU tới môn tự chọn IT076IU, IT056IU, IT094IU chưa lần được điểm đầu.
- **IT094IU**: DS (tr. 28, 29) ghi 3 tín chỉ (3+0), các ngành khác ghi 4 (3+1). Đang lấy 4.
- Cặp lý thuyết + lab (PH015/PH016, IT067/IT099, IT068/IT098, IT105/IT106, IT110/IT126, IT115/IT127, IT128/IT129, IT074/IT101) được ghi là song hành trong `catalog.yaml`, áp dụng cho mọi ngành.
- Điều kiện chứng chỉ tiếng Anh cho luận văn chỉ ghi chú (`thesis.other`), không kiểm tra tự động được.

## Việc tiếp theo

- Nếu trường có điều kiện phức tạp hơn (ví dụ "học 1 trong 2 môn", "đạt tối thiểu 60 tín chỉ mới được học"), hãy mở rộng schema và thêm quy tắc tương ứng vào `validate.py`.
- Thêm unit test (pytest) cho từng quy tắc, dùng các file nhỏ trong `examples/`.
