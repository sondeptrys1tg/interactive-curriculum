# Kết quả thí nghiệm tiêm lỗi

Sinh bởi `tools/fault_injection.py --per-operator 25 --seed 2026` trên dữ liệu CE, CS, DS, NE (95 môn). Tổng **985** bản đột biến.

## Lỗi được tiêm

Bắt được = có ít nhất một lỗi đúng luật mong đợi. *Chỉ JSON Schema*: nếu pipeline chỉ kiểm tra cấu trúc. *Số loại lỗi TB*: trung bình mỗi bản bị báo mấy loại lỗi (lớn hơn 1 khi lỗi kéo theo hệ quả, ví dụ bỏ môn thì tổng tín chỉ cũng sai).

| Toán tử | Luật mong đợi | Số bản | Rego bắt được | Python bắt được | Chỉ JSON Schema | Số loại lỗi TB |
|---|---|---|---|---|---|---|
| Xếp môn vào cùng kỳ hoặc trước môn tiên quyết | `prerequisite-order` | 87 | 100.0% | 100.0% | 0.0% | 1.3 |
| Quên môn tiên quyết trong lộ trình | `missing-prerequisite` | 54 | 100.0% | 100.0% | 0.0% | 2.4 |
| Quên môn song hành (lab đi kèm lý thuyết) | `corequisite` | 31 | 100.0% | 100.0% | 0.0% | 2.4 |
| Dồn quá nhiều môn vào một kỳ chính | `term-credits` | 34 | 100.0% | 100.0% | 0.0% | 2.1 |
| Kỳ chính quá nhẹ (rút bớt môn) | `term-credits` | 26 | 100.0% | 100.0% | 0.0% | 2.4 |
| Kỳ hè vượt 12 tín chỉ | `term-credits` | 20 | 100.0% | 100.0% | 0.0% | 2.2 |
| Gõ sai số tín chỉ trong danh mục | `credit-split` | 100 | 100.0% | 100.0% | 0.0% | 1.9 |
| Thêm quan hệ ngược chiều tạo vòng lặp | `prerequisite-cycle` | 95 | 100.0% | 100.0% | 0.0% | 2.0 |
| Gõ nhầm mã môn trong lộ trình | `unknown-course` | 100 | 100.0% | 100.0% | 0.0% | 2.6 |
| Gõ nhầm mã môn trong quan hệ (lỗi thật ở PR #30) | `unknown-course` | 100 | 100.0% | 100.0% | 0.0% | 1.0 |
| Gõ sai loại quan hệ, ví dụ 'corequisites' (lỗi thật ở PR #30) | `schema` | 100 | 100.0% | 100.0% | 100.0% | 1.0 |
| Một môn xếp ở hai kỳ | `duplicate-in-program` | 100 | 100.0% | 100.0% | 0.0% | 1.7 |
| Xếp luận văn khi chưa đủ tín chỉ tích lũy | `thesis` | 27 | 100.0% | 100.0% | 0.0% | 3.0 |
| **Tổng** | | **874** | **100.0%** | **100.0%** | **11.4%** | **1.8** |

## Thay đổi hợp lệ (đo báo nhầm)

| Thay đổi | Số bản | Rego báo nhầm | Python báo nhầm |
|---|---|---|---|
| HỢP LỆ: đổi chỗ hai môn cùng tín chỉ, không dính quan hệ nào | 41 | 0.0% | 0.0% |
| HỢP LỆ: đổi thứ tự môn trong cùng một kỳ | 31 | 0.0% | 0.0% |
| HỢP LỆ: đổi version, nhãn kỳ, ghi chú | 39 | 0.0% | 0.0% |
| **Tổng** | **111** | **0.0%** | **0.0%** |

## Kiểm thử khác biệt Python ↔ Rego

Trên 985 bản đột biến, hai bản luật cho cùng tập lỗi (mức, luật, nội dung) ở **985/985** bản (100.0%). Riêng luật vòng lặp chỉ so tên luật vì hai bản in đường đi vòng lặp khác nhau.

## Thời gian

- Python: 8.64 ms mỗi bản (8.51 s tổng).
- Rego qua OPA CLI (gộp một lần gọi, gồm cả JSON Schema): 27.59 ms mỗi bản (27.17 s tổng).

Chi tiết từng bản đột biến: `results.csv`.
