# Dịch vụ AI (phần của AI)

Dịch vụ nhận kế hoạch học mà sinh viên vừa kéo thả trên web và trả về nhận xét: kỳ nào quá tải, môn nào nên học trước, gợi ý lộ trình. Web gọi dịch vụ này qua HTTP; hai bên chỉ phụ thuộc nhau qua `contracts/ai-api.yaml`.

Thư mục này hiện là **khung mẫu** bằng FastAPI. Phần nhận xét chỉ là một luật đơn giản (cảnh báo khi một kỳ có hơn 6 môn). Bạn thay logic bằng mô hình thật, miễn là giữ đúng hợp đồng API và "hợp đồng CI" ở dưới.

## Khung mẫu đang có

| File | Việc |
|---|---|
| `app/main.py` | `GET /health`, `POST /v1/plan/review` với model Pydantic khớp hợp đồng |
| `tests/test_main.py` | 4 test: health, kế hoạch hợp lệ, kỳ quá tải, ngành không hợp lệ trả 422 |
| `requirements.txt` | Thư viện để chạy (FastAPI, Uvicorn) |
| `requirements-dev.txt` | Thêm pytest, httpx, ruff để test và lint |
| `ruff.toml`, `pytest.ini` | Cấu hình lint và test |
| `Dockerfile` | Python 3.12 slim, chạy bằng user thường, có `HEALTHCHECK` |

## Hợp đồng CI (phải giữ)

Job `ai` trong `.github/workflows/ci.yml` chạy trong `services/ai/`:

```bash
pip install -r requirements-dev.txt
ruff check .
pytest -q
docker build -t ic-ai:ci .
```

Job `contract` chạy `python scripts/check_contract.py` từ thư mục gốc. Script này gọi thử từng endpoint trong hợp đồng, dùng `example` trong hợp đồng làm request, rồi kiểm response theo schema. Job chạy khi bạn sửa `services/ai/` hoặc `contracts/`.

- Container chạy ở **cổng 8000** và `GET /health` trả **200**, có `status: "ok"`.
- Python **3.12**.
- **Không commit mô hình lớn vào Git.** Tải lúc build image hoặc lúc khởi động, từ Hugging Face hoặc GitHub Release. Ghi phiên bản mô hình vào biến `MODEL_VERSION`; nó được trả ra trong `/health` và trong mọi response, để biết nhận xét nào do mô hình nào đưa ra.
- Cần GPU, thư viện nặng (torch, ...) hoặc bước cài khác thì báo DevOps sửa `ci.yml` và `Dockerfile`.

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `MODEL_VERSION` | `placeholder-0` | Phiên bản mô hình nhận xét kế hoạch, hiện trong `/health` và response |

## Chạy ở máy

```bash
cd services/ai
pip install -r requirements-dev.txt
ruff check .
pytest -q
uvicorn app.main:app --reload --port 8000      # http://localhost:8000/docs
```

Kiểm tra khớp hợp đồng như CI, từ thư mục gốc repo:

```bash
pip install -r scripts/requirements.txt
python scripts/check_contract.py
# OK  GET /health
# OK  POST /v1/plan/review
```

Ghép với web và chạy smoke test (cần Docker):

```bash
docker compose -f infra/compose/docker-compose.yml up --build --wait -d
bash scripts/smoke-test.sh
docker compose -f infra/compose/docker-compose.yml down
```

## Thông báo và hỏi đáp bằng Claude (đã chạy)

Hai endpoint dùng Claude, phục vụ cổng web và kênh thông báo. Phần nhận xét kế hoạch (`/v1/plan/review`) vẫn để người làm AI thay.

| Endpoint | Việc | Không có AI thì |
|---|---|---|
| `POST /v1/change/message` | Viết thông báo thay đổi cho **một người nhận** (sinh viên trực tiếp/gián tiếp, giảng viên, trưởng khoa) trên **một kênh** (email, Zalo, Messenger, Discord, Telegram, Teams), đúng giọng và độ dài của kênh | Câu mẫu |
| `POST /v1/curriculum/ask` | Hỏi đáp về chương trình **đã phát hành** (đọc `catalog.json`, `<ngành>.json` trên Pages) | Tra cứu theo mã môn có trong câu hỏi |

Nguyên tắc:

- **AI không sửa, không phát hành.** Nó chỉ viết chữ từ dữ liệu đã có; chương trình vẫn đi qua luật kiểm tra, PR và người duyệt.
- **Bộ kiểm chống bịa.** Bản AI bị loại (dùng câu mẫu, lý do ghi trong `notes`) nếu nhắc mã môn, phiên bản hay đường link không có trong đầu vào, thiếu phiên bản mới, hoặc dài quá giới hạn kênh. Hỏi đáp nhắc mã môn không có trong danh mục cũng bị loại.
- **Luôn trả lời được.** Không có khóa, hết trần chi phí, Claude lỗi hay từ chối: dùng câu mẫu, `source: "template"`.
- **Trần chi phí mỗi ngày** (`AI_MAX_USD_PER_DAY`, mặc định 1 USD), ước tính từ token thật; `/health` cho biết số lần gọi và tiền đã dùng hôm nay.
- Phần quy tắc và dữ liệu chương trình nằm đầu prompt và được đánh dấu cache, nên hỏi nhiều câu liền nhau về cùng ngành rẻ hơn.

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `AI_PROVIDER` | `anthropic` nếu có `ANTHROPIC_API_KEY`, không thì `off` | `anthropic` (Claude API), `bedrock` (Amazon Bedrock, dùng quyền IAM của máy), `off` |
| `ANTHROPIC_API_KEY` | | Khóa Claude API (secret, không commit) |
| `AWS_REGION` | `us-east-1` | Khi `AI_PROVIDER=bedrock` |
| `AI_MODEL` | `claude-opus-5-5` | Mô hình |
| `AI_MAX_USD_PER_DAY` | `1` | Trần chi phí ước tính mỗi ngày |
| `CURRICULUM_URL` | trang Pages của repo | Nơi đọc dữ liệu đã phát hành |
| `CURRICULUM_DIR` | | Đọc từ thư mục (kết quả `curriculum/tools/export.py`) thay cho Pages, dùng khi thử và trong CI |

Chi phí ước tính với `claude-opus-5-5` ($4 / $20 cho 1 triệu token vào / ra): một thông báo khoảng 1.500 token vào và 300 ra, khoảng 0,012 USD; một câu hỏi đáp gửi kèm dữ liệu khoảng 2.000 token mỗi ngành (cả 4 ngành khoảng 7.000, phần này được cache khi đủ dài) và nhận khoảng 300 token, khoảng 0,015-0,035 USD. Một lần phát hành gửi cho 200 người là khoảng 2-3 USD nếu viết riêng từng người; nên viết theo nhóm (3-6 kiểu người nhận × số kênh) rồi điền tên, chỉ khoảng 0,1-0,3 USD.

**Đánh giá với Claude thật** (tốn vài cent, chạy tay): `python evals/run_eval.py --out eval.json`. Bộ ca trong `evals/cases.yaml`: thông báo cho từng kiểu người nhận và kênh, một ca chèn lệnh trong dữ liệu, câu hỏi về kỳ học, tiên quyết, luận văn, môn kỳ hè, câu hỏi ngoài dữ liệu và câu hỏi chèn lệnh. Test trong CI (`tests/test_ai_features.py`) chạy không cần mạng, thay Claude bằng bản giả, kiểm câu mẫu, bộ kiểm, đường dự phòng và trần chi phí.

## Hợp đồng API

`contracts/ai-api.yaml` (OpenAPI 3.1) là điểm ghép duy nhất với web. Web đang được phát triển với AI giả sinh từ chính file này, nên:

- Muốn đổi request hoặc response thì **sửa hợp đồng trước**, trong một PR riêng có Dev cùng duyệt, rồi mới sửa code.
- Thêm endpoint mới thì ghi vào hợp đồng, kèm `example` cho request, để job `contract` gọi thử được. Endpoint có trong code mà không có trong hợp đồng sẽ bị nhắc trong log.
- Phần `/v1/plan/review` của hợp đồng vẫn là bản nháp: `program` chỉ có `IT, CS, DS` và ví dụ dùng mã môn giả (`MTH101`). Việc đầu tiên nên làm cùng Dev là chốt lại theo 4 ngành `CS, CE, NE, DS` và mã môn thật (`IT116IU`, ...). Nhớ sửa cả `Literal[...]` trong `app/main.py` và test.

## Dùng dữ liệu và luật curriculum

Dữ liệu chính thức của 4 ngành được phát hành lên GitHub Pages mỗi lần DevOps gắn tag:

```
https://sondeptrys1tg.github.io/interactive-curriculum/catalog.json   95 môn: mã, tên, tín chỉ lý thuyết + thực hành
https://sondeptrys1tg.github.io/interactive-curriculum/cs.json        lộ trình, tự chọn, quan hệ môn, quy định (cũng có ce, ne, ds)
```

Định dạng chi tiết ở [curriculum/README.md](../../curriculum/README.md) và `curriculum/schema/`. Quan hệ môn có 3 loại: `prerequisite`, `previous`, `corequisite`.

**Chia việc với bộ luật có sẵn.** Lỗi "cứng" như sai tiên quyết, kỳ chính ngoài 14-24 tín chỉ, kỳ hè quá 12, chưa đủ tín chỉ để làm luận văn đã được bộ luật trong `curriculum/policy/curriculum.rego` (và `curriculum/tools/validate.py`) bắt chính xác 100% trong thí nghiệm tiêm lỗi (`curriculum/experiments/fault-injection/`). Mô hình không cần học lại những luật đó. Nên tập trung vào phần luật không làm được:

- Gợi ý: kỳ nào nặng về độ khó dù đủ tín chỉ, nên đổi môn nào cho cân.
- Dự đoán: nguy cơ rớt hoặc trễ tiến độ dựa trên môn đã học (`completed`).
- Giải thích: viết lại lỗi của bộ luật thành lời dễ hiểu cho sinh viên.

Nếu cần dữ liệu huấn luyện, `curriculum/tools/fault_injection.py` sinh được hàng trăm kế hoạch sai có nhãn loại lỗi, từ dữ liệu thật.

## Việc cần làm (gợi ý thứ tự)

1. Chốt hợp đồng API với Dev (4 ngành, mã môn thật).
2. Đọc `catalog.json` và `<ngành>.json` thay cho dữ liệu giả.
3. Thay logic trong `review_plan` bằng mô hình thật, giữ hợp đồng và thêm test.
4. Tải mô hình lúc build hoặc khởi động, đặt `MODEL_VERSION`.
5. Báo DevOps thời gian trả lời và bộ nhớ cần dùng, để cấu hình staging và theo dõi.

Mỗi việc là một nhánh `ai/...` và một PR. Merge khi `ci-ok` xanh.
