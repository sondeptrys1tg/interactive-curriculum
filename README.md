# Interactive Curriculum

Repo chung cho cả nhóm 3 người. Mỗi người làm trong thư mục của mình và có CI riêng, sau đó hệ thống được ghép lại bằng Docker Compose.

| Phần | Người phụ trách | Thư mục | Hiện trạng |
|---|---|---|---|
| Web (frontend + backend) | Dev | `apps/web/` | Bản giữ chỗ Node.js, Dev thay bằng app thật |
| Dịch vụ AI | AI | `services/ai/` | Bản giữ chỗ FastAPI, AI thay bằng mô hình thật |
| Curriculum-as-Code, hạ tầng, CI/CD | DevOps | `curriculum/`, `infra/`, `scripts/`, `.github/` | Chạy được |
| Hợp đồng API web ↔ AI | Dev + AI | `contracts/ai-api.yaml` | Bản đầu, cần cả nhóm chốt |

Thiết kế pipeline chi tiết nằm ở [docs/pipeline.md](docs/pipeline.md).

## Quy tắc để làm riêng mà vẫn ghép được

Mỗi phần chỉ cần giữ đúng **"hợp đồng CI"** dưới đây. Bên trong viết bằng gì cũng được.

**Web (`apps/web/`)**
- Có các lệnh `npm ci`, `npm run lint`, `npm test`, `npm run build` (đổi sang pnpm hoặc framework khác thì báo DevOps sửa `ci.yml`).
- Có `Dockerfile` chạy ở cổng 3000 và endpoint `GET /health` trả về 200.
- Đọc địa chỉ AI từ biến môi trường `AI_URL`, không hardcode.

**AI (`services/ai/`)**
- `pip install -r requirements-dev.txt`, `ruff check .`, `pytest` đều phải chạy được.
- Có `Dockerfile` chạy ở cổng 8000 và endpoint `GET /health`.
- Đúng với `contracts/ai-api.yaml`, được kiểm tự động bằng job `contract`.
- Mô hình lớn **không** commit vào Git: tải lúc build hoặc lúc khởi động (từ Hugging Face, GitHub Release, ...).

**Hợp đồng API (`contracts/ai-api.yaml`)**
- Đây là điểm ghép duy nhất giữa web và AI. Muốn đổi định dạng request hay response thì sửa file này trước, trong một Pull Request riêng mà cả Dev và AI cùng duyệt.
- Khi AI chưa xong, Dev dùng AI giả sinh từ hợp đồng (xem phần chạy ở máy bên dưới), nên không phải chờ AI.

## Chạy ở máy

```bash
# Từng phần
cd apps/web && npm ci && npm test
cd services/ai && pip install -r requirements-dev.txt && pytest
cd curriculum && pip install -r requirements.txt && python tools/validate.py --data data

# Ghép cả hệ thống và kiểm tra nhanh
docker compose -f infra/compose/docker-compose.yml up --build --wait -d
bash scripts/smoke-test.sh
docker compose -f infra/compose/docker-compose.yml down

# Dev làm web với AI giả (không cần code AI)
AI_URL=http://ai-mock:8000 docker compose -f infra/compose/docker-compose.yml --profile mock up --no-deps web ai-mock
```

## CI làm gì

| Workflow | Khi nào chạy | Việc làm |
|---|---|---|
| `ci.yml` | Mọi Pull Request, merge vào main | Chỉ chạy phần có thay đổi: web (lint, test, build, docker build), ai (ruff, pytest, docker build), contract (AI khớp hợp đồng), curriculum (validate). Job `ci-ok` tổng hợp kết quả. |
| `integration.yml` | Merge vào main, 2h sáng mỗi ngày, bấm tay | Ghép web + ai bằng Compose, chạy smoke test. Nếu qua thì đẩy image lên GHCR và quét lỗ hổng bằng Trivy. |
| `curriculum-publish.yml` | Gắn tag `cs-2026.2`, `it-2026.1`, ... | Validate lại và tạo changelog so với phiên bản trước. |

## Cài đặt lần đầu trên GitHub (DevOps làm)

1. Tạo repo, đẩy toàn bộ thư mục này lên nhánh `main`.
2. Sửa `.github/CODEOWNERS`: thay `@dev-user`, `@ai-user`, `@devops-user` bằng username thật.
3. Vào Settings → Branches → thêm rule cho `main`:
   - Require a pull request before merging, với 1 approval và yêu cầu review từ Code Owners.
   - Require status checks to pass, chọn **`ci-ok`** (chỉ cần chọn check này).
   - Không cho push thẳng vào `main`.
4. Vào Settings → Actions → General → Workflow permissions: bật "Read and write permissions" để đẩy được image lên GHCR.
5. Mở một Pull Request thử để kiểm tra CI chạy xanh.

## Quy trình làm việc hằng ngày

- Tạo nhánh ngắn từ `main`: `web/login-page`, `ai/plan-review-model`, `devops/compose-db`, ...
- Mở Pull Request sớm (dạng draft cũng được). CI chạy cho phần bạn sửa.
- Merge khi `ci-ok` xanh và người phụ trách đã duyệt. Sau khi merge, Integration sẽ ghép thử toàn hệ thống.

