# Thí nghiệm phần A: chọn người nhận chính xác hơn

Câu hỏi (RQ1): gửi có chọn lọc giảm được bao nhiêu tin so với gửi cho tất cả, mà không bỏ sót người bị ảnh hưởng?

So hai cách chọn sinh viên bị ảnh hưởng khi chương trình đổi:

| | Cách cũ (`impact.downstream`) | Cách mới (`tools/propagation.py`, SON viết) |
|---|---|---|
| Môn bị kéo theo | Bao đóng bắc cầu: mọi môn phía sau, qua mọi loại quan hệ | Chỉ lan qua cạnh được kích hoạt: tiên quyết luôn lan; học trước chỉ khi khoảng cách kỳ bị rút ngắn; song hành chỉ một bước từ môn bị đổi |
| Sinh viên | Kế hoạch có môn bị đổi hoặc bị kéo theo | Chỉ xét môn chưa học (kỳ của môn >= kỳ hiện tại của sinh viên) |

Công thức, ký hiệu và nguồn (Arnold và Bohner 1993; Heileman và cộng sự 2018): tài liệu "Thuật toán của hệ thống:
hiện trạng và hướng cải thiện", mục "Công thức cho A".

## Việc của SON

1. Viết 4 hàm trong `curriculum/tools/propagation.py` (đánh dấu `SON VIẾT`): `edge_active`, `propagate`,
   `remaining`, `classify`. Chạy `pytest -q -rs tests/test_propagation.py` từ `curriculum/`: test của hàm nào
   chưa có code thì bị bỏ qua, viết xong thì tự chạy. Có một test chạy trên dữ liệu thật của cả 4 ngành
   (`R(C) ⊆ R0(C)`).
2. Gán nhãn: mở `labels.yaml`, với mỗi lần đổi, điền `truly_affected` là các môn THẬT SỰ bị ảnh hưởng (ngoài
   `changed`). Gợi ý: xem `closure_candidates` (cách cũ chọn) và hỏi "sinh viên học môn này có phải đổi kế hoạch
   không?". Để `null` thì lần đổi đó bị bỏ qua. Có 2 lần phát hành thật có đổi môn và 30 lần dời một môn sang kỳ kề
   bên (giả lập, seed cố định). Muốn tạo lại: `python experiments/recipient-precision/evaluate.py template`
   (ghi đè nhãn đã điền).
3. Đo: `python experiments/recipient-precision/evaluate.py run --out experiments/recipient-precision/results.md`.
   Bảng có số tin gửi, precision, recall, F2 của cả hai cách. Chưa viết code thì chỉ có cột cách cũ.
4. Thử trên báo cáo tác động: `python tools/impact.py --base cs-2026.1 --propagation conditional`.

## Cách đo

- Sinh viên giả lập: mỗi ngành, mỗi kỳ hiện tại 1 đến 9 có 10 người, kế hoạch là lộ trình chuẩn của bản mới.
  Lý do: dữ liệu người nhận thật chưa có kỳ hiện tại (cần thêm khóa nhập học, `current_term`).
- Sự thật: sinh viên còn môn chưa học thuộc `changed` hoặc `truly_affected`.
- precision = |Ŝ ∩ S*| / |Ŝ|, recall = |Ŝ ∩ S*| / |S*|, F2 = 5PR / (4P + R) (nặng về recall: bỏ sót người
  bị ảnh hưởng tệ hơn gửi thừa). Mục tiêu: precision cao nhất với recall ≥ 0,95.
- Hạn chế cần ghi trong báo cáo: sự thật do một người gán; sinh viên là giả lập; định nghĩa sự thật dùng chung luật
  "môn chưa học" với cách mới, nên phần tăng precision do luật này là theo định nghĩa, phần do lan có điều kiện mới
  là kết quả đo.

## Chưa làm (để SON quyết)

- Đưa `current_term` vào dữ liệu người nhận của Delivery Service và `notify.py` (hiện chỉ `impact.py` và bộ đo dùng).
- Độ phức tạp Heileman (`ΔSC`) trong báo cáo tác động: hướng phát triển.
