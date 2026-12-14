# Web (phần của Dev)

Frontend và backend của Interactive Curriculum: sinh viên kéo thả kế hoạch học, xem lỗi tiên quyết và tín chỉ ngay khi kéo, nộp kế hoạch; giảng viên mở môn theo kỳ.

Thư mục này hiện là **khung mẫu** bằng Node.js thuần. Nó chỉ để CI, Docker và Compose chạy được từ ngày đầu. Bạn thay toàn bộ bằng app thật (Next.js, Express, NestJS, ...), miễn là giữ đúng "hợp đồng CI" ở dưới.

## Khung mẫu đang có

| File | Việc |
|---|---|
| `src/app.js` | `GET /health` và `POST /api/plan/review` (chuyển kế hoạch sang dịch vụ AI, trả 502 nếu AI không chạy) |
| `src/server.js` | Đọc biến môi trường, mở cổng |
| `test/app.test.js` | 3 test với AI giả: health, chuyển tiếp sang AI, AI không chạy |
| `scripts/lint.js`, `scripts/build.js` | Lint và build giữ chỗ. Thay bằng ESLint và lệnh build của framework |
| `Dockerfile` | Build 2 tầng, Node 22, chạy bằng user `node`, có `HEALTHCHECK` |

## Hợp đồng CI (phải giữ)

Job `web` trong `.github/workflows/ci.yml` chạy đúng các lệnh này trong `apps/web/`:

```bash
npm ci
npm run lint
npm test
npm run build
docker build -t ic-web:ci .
```

- Container chạy ở **cổng 3000** và `GET /health` trả **200**. Integration và smoke test dựa vào điều này.
- Địa chỉ dịch vụ AI đọc từ biến **`AI_URL`**, không hardcode.
- Node **22** (LTS). Dependabot được cấu hình để không tự đề xuất lên bản Node lớn hơn.
- `package-lock.json` phải được commit, vì `npm ci` cần nó.
- Đổi sang pnpm, yarn hoặc thêm bước (ví dụ test trình duyệt bằng Playwright) thì báo DevOps sửa `ci.yml`.

Biến môi trường khung mẫu đang dùng:

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `PORT` | `3000` | Cổng web |
| `AI_URL` | `http://localhost:8000` | Địa chỉ dịch vụ AI (trong Compose là `http://ai:8000`) |
| `APP_VERSION` | `dev` | Hiện trong `/health`, Compose đặt thành `local` |

## Chạy ở máy

```bash
cd apps/web
npm ci
npm test                 # pass 3, fail 0
npm run dev              # http://localhost:3000/health
```

Làm web mà **không cần code AI**: chạy AI giả sinh từ hợp đồng (cần Docker), từ thư mục gốc repo:

```bash
AI_URL=http://ai-mock:8000 docker compose -f infra/compose/docker-compose.yml --profile mock up --no-deps web ai-mock
```

AI giả (Prism) trả dữ liệu mẫu đúng định dạng `contracts/ai-api.yaml` ở cổng 8001 trên máy, web ở cổng 3000. Chạy web ngoài Docker thì đặt `AI_URL=http://localhost:8001 npm run dev`.

Ghép với AI thật và kiểm tra nhanh, như CI Integration làm:

```bash
docker compose -f infra/compose/docker-compose.yml up --build --wait -d
bash scripts/smoke-test.sh
docker compose -f infra/compose/docker-compose.yml down
```

## Dùng dữ liệu và luật curriculum

**Không nhập tay dữ liệu môn học.** DevOps phát hành dữ liệu chính thức của 4 ngành lên GitHub Pages mỗi lần gắn tag:

```
https://sondeptrys1tg.github.io/interactive-curriculum/catalog.json   danh mục 95 môn
https://sondeptrys1tg.github.io/interactive-curriculum/cs.json        cũng có ce, ne, ds
```

Một file ngành có dạng (rút gọn):

```json
{
  "program": "CS", "name": "Computer Science", "version": "2026.3",
  "rules": { "min_credits_per_term": 14, "max_credits_per_term": 24, "max_credits_summer": 12,
             "total_credits": 130, "thesis": { "course": "IT058IU", "min_accumulated_credits": 108 } },
  "terms": [
    { "term": 1, "label": "Year 1. Sem 1", "kind": "main", "credits": 17,
      "courses": [ { "code": "IT116IU", "name": "C/C++ Programming", "credits": 4, "theory": 3, "lab": 1 } ] }
  ],
  "electives": [ { "group": "major", "kind": "list", "courses": [ ... ] } ],
  "relations": [ { "from": "PH013IU", "to": "PH015IU", "type": "prerequisite", "verified": true } ]
}
```

- `type` của quan hệ: `prerequisite` (phải đạt môn trước), `previous` (phải học trước, không cần đạt), `corequisite` (cùng kỳ hoặc trước).
- `kind: summer` là kỳ hè. Môn Giáo dục thể chất có `counts_toward_total: false`, không tính vào tín chỉ kỳ.
- Định dạng đầy đủ: `curriculum/schema/*.schema.json` và [curriculum/README.md](../../curriculum/README.md).

Có thể tải JSON lúc build, hoặc seed vào database lúc khởi động, rồi đọc lại khi có phiên bản mới (`version` tăng).

**Luật kiểm tra kế hoạch:** đừng viết lại bằng tay trong JavaScript, vì hai bản luật sớm muộn sẽ lệch nhau. Luật đã có ở `curriculum/policy/curriculum.rego` (Open Policy Agent), cùng kết quả với `curriculum/tools/validate.py` và được CI so khớp ở mọi PR. DevOps đang chuẩn bị bản biên dịch sang **WebAssembly** để web gọi thẳng trong trình duyệt, dùng gói npm `@open-policy-agent/opa-wasm`. Trước khi có bản đó, nếu cần kiểm tra ở backend thì báo DevOps, hoặc chạy OPA server với thư mục `curriculum/policy/`.

## Gọi dịch vụ AI

Web gọi AI qua `POST ${AI_URL}/v1/plan/review`. Request và response được định nghĩa trong `contracts/ai-api.yaml`. Muốn đổi định dạng thì mở PR riêng sửa hợp đồng trước, có cả AI duyệt, rồi mới sửa code hai bên. Job `contract` trong CI sẽ đỏ nếu dịch vụ AI không còn khớp.

Hợp đồng hiện vẫn là bản nháp, chỉ có `program` là `IT, CS, DS` và mã môn giả. Việc đầu tiên nên làm cùng AI là chốt lại theo 4 ngành `CS, CE, NE, DS` và mã môn thật.

## Gửi thay đổi chương trình đi duyệt và phát hành (Release API)

Màn kéo thả **chương trình đào tạo** (khoa đổi kỳ, đổi chỗ môn, sửa đề cương) là của web. Phần sau khi bấm (kiểm tra
luật, đánh giá tác động, mở PR, CI, duyệt bốn mắt, phát hành, gửi thông báo) là của DevOps, gọi qua Release API của
cổng web: hợp đồng `contracts/release-api.yaml`, hướng dẫn ở [services/portal/README.md](../../services/portal/README.md#release-api-cho-web-của-nhóm-v1).
Gọi từ máy chủ web với khóa riêng của web nhóm (`icp_...`, quản trị cổng cấp, chỉ dùng được với các khoa ghi trên khóa; khi thử dùng `RELEASE_API_TOKEN` của stack) và email người đang đăng nhập. Chưa có cổng web chạy thì dùng mock:
`npx @stoplight/prism-cli mock contracts/release-api.yaml -p 4011`.

## Việc cần làm (gợi ý thứ tự)

1. Chọn stack, thay khung mẫu, giữ đủ 4 lệnh npm, cổng 3000 và `/health`.
2. Chốt hợp đồng API với AI (4 ngành, mã môn thật).
3. Đọc dữ liệu từ `catalog.json` và `<ngành>.json`, dựng màn hình lộ trình chuẩn.
4. Kéo thả kế hoạch cá nhân, kiểm tra bằng bộ luật Rego (WASM).
5. Lưu kế hoạch: DevOps sẽ thêm Postgres vào Compose, báo trước bạn cần những bảng gì.
6. Phần giảng viên mở môn theo kỳ.

Mỗi việc là một nhánh `web/...` và một PR. Merge khi `ci-ok` xanh.
