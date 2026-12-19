# 0022. Git là nguồn chuẩn duy nhất của nội dung; cơ sở dữ liệu chỉ giữ trạng thái quy trình và phân phối

- Trạng thái: Chấp nhận
- Ngày: 2026-12-19
- Mở rộng [0001](0001-curriculum-as-code.md) và mục 2 của [0014](0014-cong-web-cho-nguoi-khong-biet-code.md)

## Bối cảnh

Ngày 19/12 SON đưa ra hướng "Content Management & Delivery Platform": người dùng sửa nội dung trên cổng web kéo
thả, hệ thống lo phiên bản, kiểm tra, duyệt, phát hành và phân phối. Bản kế hoạch đầu có ví dụ lưu từng môn trong
cơ sở dữ liệu kèm `status` và `version` riêng, tức là nội dung sẽ được sửa và đánh phiên bản ngay trong DB.

Hệ thống hiện đã có ba nơi lưu: YAML trong Git, DB của cổng web (SQLite khi thử, Postgres khi chạy thật) và
Postgres của Delivery Service. Các việc sắp làm (bảng trạng thái phát hành, thêm/bỏ môn, sửa tín chỉ và tiên quyết,
tải Excel lên cổng web) đều dễ bị làm theo cách nhanh là ghi thẳng nội dung vào DB. Nếu vậy sẽ có hai nơi cùng được
sửa nội dung, phải đồng bộ hai chiều, và mất lịch sử, review, CI, tag mà toàn bộ pipeline phát hành dựa vào.

## Quyết định

1. **Mỗi loại dữ liệu có đúng một nơi được sửa.**

   | Dữ liệu | Nơi lưu (system of record) | Ai được sửa |
   |---|---|---|
   | Chương trình (`curriculum/data/programs/*.yaml`), danh mục môn (`catalog.yaml`), đề cương | Git, nhánh `main` | Chỉ qua Pull Request có `ci-ok` xanh. PR có thể do cổng web, Release API, issue form hoặc người dùng Git mở |
   | Bản nháp, trạng thái duyệt, người soạn/người duyệt, thành viên khoa, khóa API, nhật ký thao tác | DB của cổng web | Cổng web |
   | Người đăng ký, lượt gửi, số lần thử, hàng chết, trạng thái đồng bộ đích (`sync_targets`), tài khoản kênh của khoa | Postgres của Delivery Service | Delivery Service |
   | HTML, JSON, PDF, tin tức, RSS, báo cáo, manifest | Sinh ra từ một tag khi phát hành (Pages, Releases) | Không ai sửa tay; muốn đổi thì phát hành bản mới |

2. **Bản nháp là danh sách thao tác, không phải bản sao nội dung.** Cổng web lưu `ops` (ví dụ `move`, `edit`)
   trong bảng `requests` và áp chúng lên dữ liệu ở `main` mỗi khi xem trước. Thao tác chỉ thành nội dung thật khi
   PR merge. Thao tác mới (thêm/bỏ môn, sửa tín chỉ, sửa tiên quyết) cũng là loại `op` mới, đi qua cùng đường
   `ops → nhánh → PR → ci-ok → duyệt → merge → tag`.
3. **Dữ liệu tải lên là bản chụp, phải đổi thành thao tác.** File Excel/JSON của một phiên bản chương trình được so
   với `main` để sinh ra `ops` (hoặc một `op` thay toàn bộ ngành, ghi rõ trong PR). Không lưu file tải lên như một
   nguồn nội dung thứ hai.
4. **Thay đổi danh mục môn ảnh hưởng mọi ngành dùng môn đó.** `catalog.yaml` dùng chung cho cả 4 ngành, nên một
   yêu cầu sửa tín chỉ hay tiên quyết phải được xem trước trên mọi ngành có môn đó, không chỉ ngành của yêu cầu.
5. **Đọc trạng thái là gộp, không chép.** API và trang trạng thái phát hành (ví dụ `GET /v1/releases/{tag}/status`)
   đọc từ Delivery Service và GitHub lúc được hỏi. Nếu cần lưu tạm để nhanh thì đó là bộ nhớ đệm có thể xóa, không
   phải nơi lưu thứ hai.
6. **Kênh bên ngoài không phải nguồn.** WordPress, LMS, Pages chỉ nhận nội dung. Sửa tay ở đó bị phát hiện và báo
   lại (ADR 0012, 0013), không bao giờ được chép ngược vào Git.

## Phương án đã cân nhắc

- **Lưu nội dung trong DB, Git chỉ giữ ảnh chụp khi phát hành.** Làm editor nhanh hơn, truy vấn từng môn dễ hơn.
  Loại: phải đồng bộ hai chiều và xử lý xung đột; review, CI, lịch sử chỉ có ở mức bản phát hành, không còn ở
  từng thay đổi; mất bằng chứng "không có gì lên website mà chưa qua kiểm tra và người duyệt".
- **Phiên bản theo từng môn.** Loại: một thay đổi kỳ học thường đụng nhiều môn cùng lúc, và sinh viên học theo
  phiên bản của cả chương trình. Phiên bản theo ngành (tag `<ngành>-<năm>.<số>`) khớp với cách phòng đào tạo ban
  hành.
- **Cổng web giữ một bản sao repo đã sửa sẵn cho mỗi bản nháp.** Loại: nhiều bản nháp song song sẽ lệch khỏi
  `main`; lưu `ops` thì luôn áp được lên `main` mới nhất và báo xung đột ngay khi xem trước.

## Hệ quả

- Không cần cơ chế đồng bộ hai chiều. Xung đột chỉ có một dạng: `ops` không còn áp được lên `main` mới, và cổng web
  báo lỗi đó khi xem trước hoặc khi CI chạy.
- Mọi bản phát hành truy được về PR, người soạn, người duyệt, kết quả CI và manifest có chữ ký.
- Mỗi tính năng soạn thảo mới tốn thêm một bước: định nghĩa `op` và cách áp nó trong `curriculum/tools`. Đây là cái
  giá có chủ ý.
- Truy vấn "môn nào đổi tín chỉ trong năm nay" phải đọc lịch sử Git hoặc báo cáo phát hành, không có sẵn trong DB.
- Báo cáo và slide mô tả cổng web là "giao diện soạn và duyệt", không gọi là CMS lưu nội dung.
