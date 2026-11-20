# Interactive Curriculum

Repo chung của nhóm 3 người làm khóa luận "chương trình đào tạo tương tác". Sinh viên lập và nộp kế hoạch học (kéo thả, có kiểm tra tiên quyết và tín chỉ), giảng viên mở môn theo kỳ, dữ liệu 4 ngành CS, CE, NE, DS dùng chung một danh mục môn.

Mỗi người làm trong thư mục của mình với CI riêng. Các phần ghép với nhau qua hợp đồng API và Docker Compose.

| Phần | Người phụ trách | Thư mục | Hiện trạng | Đọc trước |
|---|---|---|---|---|
| Web (frontend + backend) | Dev | `apps/web/` | Khung mẫu Node.js, chờ app thật | [apps/web/README.md](apps/web/README.md) |
| Dịch vụ AI | AI | `services/ai/` | Khung mẫu FastAPI, chờ mô hình thật | [services/ai/README.md](services/ai/README.md) |
| Hợp đồng API web ↔ AI | Dev + AI | `contracts/ai-api.yaml` | Bản đầu, cần Dev và AI cùng chốt | Mục "Hợp đồng API" bên dưới |
| Curriculum-as-Code | DevOps | `curriculum/` | Chạy thật: 4 ngành đã phát hành bản 2026.3 | [curriculum/README.md](curriculum/README.md) |
| Dịch vụ gửi thông báo | DevOps | `services/delivery/` | Chạy bằng Compose, có test end-to-end trong CI, publish chưa gọi tới | [services/delivery/README.md](services/delivery/README.md) |
| Hạ tầng, CI/CD | DevOps | `infra/`, `scripts/`, `.github/` | Chạy thật | [docs/pipeline.md](docs/pipeline.md) |
| Cấu hình repo GitHub (Terraform) | DevOps | `infra/terraform/github/` | Ruleset, Pages, environment, quyền Actions dưới dạng code; plan trên PR, apply khi merge, kiểm tra drift hằng tuần | [infra/terraform/github/README.md](infra/terraform/github/README.md) |

## Dữ liệu chương trình đào tạo đã có sẵn

Phần curriculum đã chạy, nên Dev và AI **không cần tự nhập dữ liệu môn học**. Mỗi lần DevOps phát hành, dữ liệu được đưa lên GitHub Pages dưới dạng JSON:

| URL | Nội dung |
|---|---|
| `https://sondeptrys1tg.github.io/interactive-curriculum/catalog.json` | Danh mục 95 môn: mã (ví dụ `IT116IU`), tên, tín chỉ lý thuyết + thực hành |
| `https://sondeptrys1tg.github.io/interactive-curriculum/<ngành>.json` | `cs`, `ce`, `ne`, `ds`: lộ trình từng kỳ, nhóm tự chọn, quan hệ môn, quy định tín chỉ |
| `https://sondeptrys1tg.github.io/interactive-curriculum/reports/<tag>.json` | Báo cáo thay đổi của mỗi lần phát hành (ví dụ `cs-2026.3`) |

Nguồn gốc là các file YAML trong `curriculum/data/`, lấy từ HCMIU SCSE Handbook 2026-2027 và đã được đối chiếu tay. Luật kiểm tra kế hoạch (tiên quyết, 14-24 tín chỉ mỗi kỳ chính, tối đa 12 kỳ hè, điều kiện luận văn) nằm ở `curriculum/tools/validate.py` và `curriculum/policy/curriculum.rego`. Web và AI nên dùng lại bộ luật này thay vì tự viết lại. Xem phần "Dùng dữ liệu và luật curriculum" trong README của từng phần.

## Quy tắc để làm riêng mà vẫn ghép được

Mỗi phần chỉ cần giữ đúng **"hợp đồng CI"** của mình. Bên trong viết bằng gì cũng được.

| | Web (`apps/web/`) | AI (`services/ai/`) |
|---|---|---|
| Lệnh CI gọi | `npm ci`, `npm run lint`, `npm test`, `npm run build` | `pip install -r requirements-dev.txt`, `ruff check .`, `pytest` |
| Cổng và health | `Dockerfile` chạy cổng 3000, `GET /health` trả 200 | `Dockerfile` chạy cổng 8000, `GET /health` trả 200 |
| Cấu hình | Đọc địa chỉ AI từ `AI_URL`, không hardcode | Mô hình lớn không commit vào Git, tải lúc build hoặc lúc khởi động |
| Ràng buộc với bên kia | Gọi AI đúng `contracts/ai-api.yaml` | Trả đúng `contracts/ai-api.yaml`, job `contract` kiểm tự động |

Đổi công cụ (pnpm, Next.js, Poetry, ...) thì báo DevOps để sửa `.github/workflows/ci.yml`.

## Hợp đồng API

`contracts/ai-api.yaml` (OpenAPI 3.1) là **điểm ghép duy nhất** giữa web và AI.

- Muốn đổi định dạng request hoặc response thì sửa file này trước, trong một Pull Request riêng mà cả Dev và AI cùng duyệt.
- Khi AI chưa xong, Dev chạy AI giả sinh từ hợp đồng (Prism), nên không phải chờ AI.
- **Việc cần chốt sớm:** hợp đồng hiện vẫn là bản nháp ban đầu. `program` chỉ có `IT, CS, DS`, ví dụ dùng mã môn giả như `MTH101`. Cần đổi sang 4 ngành `CS, CE, NE, DS` và mã môn thật (`IT116IU`, ...).

## Chạy ở máy

```bash
# Từng phần
cd apps/web && npm ci && npm test
cd services/ai && pip install -r requirements-dev.txt && pytest
cd curriculum && pip install -r requirements.txt && python tools/validate.py --data data
cd services/delivery && docker compose -f compose.yaml -f compose.test.yaml up -d --build --wait && python tests/e2e.py

# Ghép cả hệ thống (cần Docker) và kiểm tra nhanh
docker compose -f infra/compose/docker-compose.yml up --build --wait -d
bash scripts/smoke-test.sh
docker compose -f infra/compose/docker-compose.yml down

# Dev làm web với AI giả, không cần code AI
AI_URL=http://ai-mock:8000 docker compose -f infra/compose/docker-compose.yml --profile mock up --no-deps web ai-mock
```

## CI làm gì

| Workflow | Khi nào chạy | Việc làm |
|---|---|---|
| `ci.yml` | Mọi Pull Request, merge vào main | Chỉ chạy phần có thay đổi: web (lint, test, build, docker build), ai (ruff, pytest, docker build), contract (AI khớp hợp đồng), curriculum (validate, Rego, comment đánh giá tác động), delivery (dựng dịch vụ gửi thông báo và chạy test end-to-end). Job `ci-ok` gom kết quả. |
| `integration.yml` | Merge vào main, 2h sáng mỗi ngày, bấm tay | Ghép web + ai bằng Compose, chạy smoke test. Qua thì đẩy image lên GHCR (`ghcr.io/sondeptrys1tg/interactive-curriculum/{web,ai}`) và quét lỗ hổng bằng Trivy. |
| `curriculum-publish.yml` | Gắn tag `<ngành>-<phiên bản>`, ví dụ `cs-2026.3` | Validate, đánh giá tác động, báo cáo thay đổi, deploy GitHub Pages, ghi GitHub Release, báo Teams, Telegram và email cho sinh viên bị ảnh hưởng. |
| `terraform-github.yml` | PR hoặc merge sửa `infra/terraform/github/`, 8h sáng thứ Hai, bấm tay | Plan và comment lên PR; merge thì apply; hằng tuần so cài đặt thật với code, lệch thì mở issue. |

## Quy trình làm việc hằng ngày

1. Kéo `main` mới nhất trước khi tạo nhánh: `git checkout main && git pull`.
2. Tạo nhánh ngắn theo phần mình: `web/login-page`, `ai/plan-review-model`, `devops/compose-db`, ...
3. Mở Pull Request sớm (draft cũng được). CI chỉ chạy cho phần bạn sửa.
4. Merge khi `ci-ok` xanh. Không push thẳng vào `main`: ruleset của `main` bắt buộc qua PR và `ci-ok`.
5. Sau khi merge, Integration ghép thử toàn hệ thống. Run đỏ thì xem log trong tab Actions.

Khi cả nhóm đã vào repo, DevOps sẽ thay username thật vào `.github/CODEOWNERS` và bật lại yêu cầu 1 người duyệt, để PR sửa thư mục nào thì người phụ trách thư mục đó duyệt.
