# 0015. AI chỉ viết chữ từ dữ liệu đã có, luôn có bộ kiểm và câu mẫu dự phòng

- Trạng thái: Chấp nhận
- Ngày: 2026-12-01

## Bối cảnh

Buổi họp 30/11: thầy đề nghị đưa AI vào hệ thống. Hệ thống gửi thông báo tới sinh viên, giảng viên, trưởng khoa trên
nhiều kênh (email, Zalo, Messenger, Discord, Teams); cùng một thay đổi cần viết khác nhau theo người nhận và kênh.
Người dùng không biết code cũng cần hỏi nhanh "môn này học kỳ mấy, cần học gì trước". Mô hình ngôn ngữ có thể bịa
(mã môn, phiên bản, link), tốn tiền theo lượt gọi, và có thể không sẵn sàng.

## Quyết định

1. **AI không chạm vào chương trình.** Không sửa YAML, không mở PR, không phát hành. Luật kiểm tra (validate.py, Rego),
   PR, `ci-ok` và người duyệt giữ nguyên vai trò.
2. **Hai việc**: viết thông báo theo người nhận và kênh (`/v1/change/message`), hỏi đáp trên bản đã phát hành
   (`/v1/curriculum/ask`, đọc JSON trên Pages, không đọc bản nháp).
3. **Bộ kiểm có thể kiểm chứng**: bản AI chỉ được dùng khi mọi mã môn, phiên bản, link trong đó có trong dữ liệu đầu vào
   và độ dài vừa kênh. Không qua thì dùng câu mẫu và ghi lý do.
4. **Luôn chạy được không có AI**: tắt khóa, hết trần chi phí ngày, lỗi mạng, bị từ chối đều trả câu mẫu.
5. **Claude qua Claude API, hoặc Amazon Bedrock** (`AI_PROVIDER=bedrock`) để dùng tài khoản AWS sẵn có. Mô hình mặc định
   `claude-opus-5-5`, effort thấp cho thông báo, trung bình cho hỏi đáp; đầu ra có cấu trúc (JSON schema).
6. **Đánh giá hai lớp**: test trong CI với mô hình giả (bộ kiểm, đường dự phòng, trần chi phí); bộ ca đánh giá với Claude thật
   (`services/ai/evals`) chạy tay, gồm cả ca chèn lệnh trong dữ liệu và câu hỏi ngoài dữ liệu.

## Phương án đã cân nhắc

- **Để AI đề xuất sửa chương trình:** hấp dẫn nhưng trùng với cổng web và luật; khó kiểm chứng; để sau khi có số liệu.
- **Chỉ câu mẫu, không AI:** rẻ, chắc chắn, nhưng một giọng cho mọi người và mọi kênh, không hỏi đáp được bằng lời thường.
- **Mô hình tự chạy (open-weight) trên máy chủ:** không tốn theo lượt gọi nhưng cần GPU, ngoài khả năng tín dụng hiện có.
- **RAG với cơ sở dữ liệu vector:** chưa cần; dữ liệu một ngành chỉ khoảng 2.000 token, đưa thẳng vào prompt.

## Hệ quả

- Thêm chi phí theo lượt gọi, có trần mỗi ngày. Nên viết theo nhóm người nhận rồi điền tên, không viết riêng từng người.
- Bộ kiểm chặn được bịa mã môn, phiên bản, link; không chặn được câu sai ý mà vẫn dùng đúng mã. Vì vậy thông báo mẫu
  hiện cho người duyệt xem trước khi phát hành.
- Tỉ lệ bản AI bị loại và chi phí đo được: số liệu cho báo cáo.
