# Thí nghiệm tiêm lỗi (fault injection)

**Câu hỏi:** bộ luật kiểm tra bắt được bao nhiêu phần trăm lỗi khi soạn chương trình đào tạo, có báo nhầm thay đổi hợp lệ không, và bản Rego có cho cùng kết quả với bản Python không?

Kết quả mới nhất: [results.md](results.md). Chi tiết từng bản đột biến: [results.csv](results.csv).

## Cách làm

1. Lấy 4 chương trình thật (CS, CE, NE, DS, 95 môn). Cả 4 đều đã hợp lệ, script kiểm tra lại điều này trước khi chạy.
2. Mỗi **toán tử đột biến** mô phỏng một loại sai sót của người soạn. Toán tử được áp lên từng chương trình, mỗi toán tử mỗi ngành tối đa 25 bản (chọn ngẫu nhiên với seed cố định, nên chạy lại ra đúng kết quả cũ).
3. Mỗi bản đột biến chạy qua ba bộ kiểm tra:
   - `validate.py`, bản luật Python cũ;
   - bộ luật Rego trong `policy/` chạy bằng OPA (có JSON Schema chạy trước);
   - chỉ JSON Schema, làm mốc so sánh: nếu pipeline chỉ kiểm tra cấu trúc thì bắt được bao nhiêu.
4. Một bản lỗi được tính là **bắt được** khi có ít nhất một lỗi **đúng luật mong đợi**. Báo lỗi ở luật khác thì không tính.
5. Các thay đổi **hợp lệ** (đổi chỗ hai môn cùng tín chỉ và không dính quan hệ nào, đổi thứ tự trong kỳ, đổi nhãn/version) dùng để đo **báo nhầm**. Tính hợp lệ của chúng được bảo đảm từ cách sinh, không dựa vào bộ luật.

Hai toán tử lấy từ **lỗi thật** trong repo: gõ nhầm mã môn trong quan hệ (IT060IU thay cho IT160IU) và gõ sai loại quan hệ (`corequisites`). Cả hai xảy ra ở PR #30 và đã bị CI chặn.

## Chạy lại

```bash
cd curriculum
python tools/fault_injection.py                      # ghi đè results.md và results.csv
python tools/fault_injection.py --per-operator 50 --seed 7
```

Cần lệnh `opa` trong PATH, hoặc biến `OPA` trỏ tới file chạy của OPA.

## Đọc kết quả thế nào

- **Bắt được 100%** nghĩa là: với **các loại lỗi đã biết** này, không có bản sai nào lọt qua. Nó **không** chứng minh bộ luật bắt được mọi lỗi. Lỗi nằm ngoài phạm vi luật vẫn lọt, ví dụ nhập sai một quan hệ nhưng thứ tự vẫn hợp lệ, hoặc dữ liệu không khớp handbook. Phần đó cần con người đối chiếu.
- **Cột "Chỉ JSON Schema"** cho thấy giá trị của luật nghiệp vụ: chỉ kiểm tra cấu trúc thì chỉ bắt được lỗi gõ sai tên trường hoặc giá trị, khoảng 11% số bản.
- **Báo nhầm 0%** loại trừ trường hợp "chặn mọi thứ thì đương nhiên bắt được hết".
- **Số loại lỗi trung bình > 1** vì một sai sót thường kéo theo hệ quả. Ví dụ bỏ một môn thì vừa thiếu tiên quyết, vừa sai tổng tín chỉ, vừa có thể làm kỳ đó dưới mức tối thiểu. Đây là hệ quả thật, không phải báo nhầm.
- **Kiểm thử khác biệt:** tỉ lệ trùng khớp giữa Python và Rego là bằng chứng bản Rego làm đúng như bản cũ. Bản Rego chính là bản sẽ chạy chung cho CI, backend và trình duyệt.

## Giới hạn

- Toán tử do nhóm thiết kế. Hai toán tử lấy từ lỗi thật, các toán tử còn lại suy từ quy chế đào tạo (handbook tr. 35–36).
- Thời gian đo bằng OPA CLI trên máy chạy CI, chưa phải WebAssembly trong trình duyệt.
- Chưa so với cách làm thủ công (giáo vụ dò PDF). Nếu có thời gian, nhờ vài người dò thủ công một mẫu nhỏ để có mốc so sánh.
