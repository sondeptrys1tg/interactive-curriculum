# Curriculum-as-Code (bản khởi đầu)

Đây là bộ khung để quản lý chương trình đào tạo IT, CS, DS dưới dạng file có version. Bộ khung cũng tự kiểm tra curriculum trong CI trước khi publish. Bạn có thể làm phần này trước khi có app: sau này app kéo thả chỉ cần đọc và ghi đúng các file YAML ở đây.

> Dữ liệu trong `data/` là **dữ liệu mẫu** rút gọn còn 4 kỳ. Khi có chương trình đào tạo thật của trường, bạn thay bằng dữ liệu thật.

## Cấu trúc

```
schema/catalog.schema.json    định dạng danh mục môn (JSON Schema)
schema/program.schema.json    định dạng chương trình của một ngành
data/catalog.yaml             danh mục môn dùng chung: mỗi môn khai báo 1 lần
data/programs/{it,cs,ds}.yaml chương trình từng ngành: môn theo kỳ, quy định tín chỉ, nhóm tự chọn
examples/broken/              ví dụ cố tình sai để demo CI chặn publish
tools/validate.py             kiểm tra toàn bộ dữ liệu
tools/diff.py                 so sánh 2 phiên bản để ra changelog và danh sách môn bị ảnh hưởng
```

Danh mục môn tách khỏi chương trình ngành. Nhờ vậy ba ngành được "thống nhất": môn IT201 là cùng một môn ở cả IT, CS và DS. Khi đổi tiên quyết của IT201, cả ba ngành đều được kiểm tra lại.

## Chạy thử

```bash
pip install -r requirements.txt
python tools/validate.py --data data              # 0 lỗi
python tools/validate.py --data examples/broken   # 8 lỗi, mã thoát 1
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
| `term-credits` | lỗi | Tín chỉ của một kỳ vượt tối đa hoặc dưới tối thiểu |
| `prerequisite-order` | lỗi | Môn được xếp cùng kỳ hoặc trước môn tiên quyết của nó |
| `missing-prerequisite` | lỗi | Môn tiên quyết không có trong chương trình |
| `corequisite` | lỗi | Môn song hành bị xếp ở kỳ sau |
| `elective-credits` | lỗi | Nhóm tự chọn không đủ tín chỉ để chọn |
| `total-credits` | lỗi | Tổng tín chỉ (bắt buộc + tự chọn tối thiểu) khác quy định |
| `elective-overlap` | cảnh báo | Môn tự chọn trùng với môn bắt buộc |
| `elective-prerequisite` | cảnh báo | Môn tự chọn cần tiên quyết mà chương trình chưa dạy trước đó |

Nên dùng **chung** các quy tắc này cho app, để app kiểm tra ngay khi sinh viên kéo thả kế hoạch cá nhân. Nếu backend viết bằng TypeScript, hãy port sang TypeScript và cho CI gọi cùng thư viện đó, để chỉ có một nguồn sự thật.

## So sánh phiên bản

```bash
git show cs-2026.1:data/programs/cs.yaml > /tmp/old.yaml
git show cs-2026.1:data/catalog.yaml     > /tmp/old-catalog.yaml
python tools/diff.py /tmp/old.yaml data/programs/cs.yaml \
  --catalog-old /tmp/old-catalog.yaml --catalog-new data/catalog.yaml
# CS 2026.1 → 2026.2
# - Chuyển CS201 từ kỳ 2 sang kỳ 3
```

Với `--format json`, script trả thêm `affected_courses`. Đây là danh sách mã môn bị thay đổi, dùng để lọc ra những sinh viên có môn đó trong kế hoạch và chỉ gửi email cho họ.

## Luồng publish trong CI

1. Giáo vụ sửa curriculum → mở Pull Request → job `curriculum` trong `.github/workflows/ci.yml` chạy `validate.py`. Có lỗi thì `ci-ok` đỏ và không merge được.
2. Merge xong, gắn tag `<ngành>-<phiên bản>` (ví dụ `cs-2026.2`) → `.github/workflows/curriculum-publish.yml` validate lại, so sánh với tag trước của cùng ngành, ghi changelog vào trang tóm tắt của lần chạy và lưu `changes.json`.
3. Các bước build web/PDF, deploy và gửi thông báo được để sẵn chỗ ở cuối workflow, sẽ thêm khi có app.

## Việc tiếp theo

- Thay dữ liệu mẫu bằng chương trình thật của 3 ngành.
- Nếu trường có điều kiện phức tạp hơn (ví dụ "học 1 trong 2 môn", "đạt tối thiểu 60 tín chỉ mới được học"), hãy mở rộng schema và thêm quy tắc tương ứng vào `validate.py`.
- Thêm unit test (pytest) cho từng quy tắc, dùng các file nhỏ trong `examples/`.
