# 0020. Mỗi bên tích hợp một khóa riêng có phạm vi khoa; email thật không nằm trong Git

- Trạng thái: Chấp nhận (thay mục 2 của ADR 0019 khi chạy thật)
- Ngày: 2026-12-14
- Người viết code: Claude (theo yêu cầu của SON: "một nền tảng ghép với nhiều bên khác nhau", hỏi về bảo mật)

## Bối cảnh

Hướng mới của đề tài (14/12): cổng web là nền tảng phát hành, nhiều bên ghép vào qua Release API (web của nhóm, cổng
thông tin trường, web riêng của một khoa). ADR 0019 dùng **một** bí mật chung `RELEASE_API_TOKEN` và tin
`X-User-Email` mà bên gọi gửi. Với một bên thì chấp nhận được; với nhiều bên thì:

- Bên nào có token cũng xưng được là bất kỳ ai, kể cả người duyệt hay quản trị của khoa khác.
- Không biết thao tác đến từ bên nào, không thu hồi được riêng một bên, không xoay token mà không làm gián đoạn
  tất cả các bên.
- Một bên lỗi vòng lặp (gọi xem trước liên tục) làm chậm cổng cho mọi bên.

Cùng lúc, `curriculum/subscribers.yaml` có 2 địa chỉ Gmail thật trong Git (từ lúc demo tháng 10).

## Quyết định

1. **Khóa riêng cho từng bên**, dạng `icp_<id>.<bí mật>` (id 8 hex công khai, bí mật 256 bit). Quản trị cấp ở trang
   Quản trị (mục **Bên tích hợp Release API**) hoặc `python -m app.apikeys create --name web-nhom --faculty cse`.
   Khóa chỉ hiện một lần, trang trả về có `Cache-Control: no-store`; cổng chỉ lưu sha256 của bí mật (bảng
   `api_clients`), so bằng `compare_digest`.
2. **Phạm vi = khoa ghi trên khóa.** Quyền của một lời gọi là phần **giao** giữa vai trò của `X-User-Email` ở từng khoa
   và phạm vi khoa của khóa. Quản trị nền tảng gọi qua khóa của một bên cũng chỉ có quyền duyệt trong phạm vi đó.
   Lộ khóa của bên A không đụng được tới khoa ngoài phạm vi của A.
3. **Thu hồi và xoay khóa không gián đoạn.** Một bên có thể có nhiều khóa cùng lúc: tạo khóa mới, bên đó đổi sang,
   thu hồi khóa cũ. Khóa thu hồi bị từ chối (401) ngay từ lời gọi tiếp theo.
4. **Giới hạn lời gọi theo khóa** (mặc định 120 lời gọi/phút, cửa sổ trượt 60 giây): vượt thì 429 kèm `Retry-After`.
   Giữ trong bộ nhớ của tiến trình cổng, đủ cho cách chạy hiện tại (một tiến trình).
5. **Nhật ký ghi cả người lẫn bên gọi**: `soan@... qua web-nhom`. Tạo và thu hồi khóa cũng vào nhật ký.
6. **`RELEASE_API_TOKEN` chỉ còn cho môi trường thử** (`PORTAL_DEV_LOGIN=1`: stack một lệnh, test, demo). Chạy thật
   cổng không nhận token chung; trang Quản trị cảnh báo đỏ nếu biến vẫn được đặt.
7. **Email thật không nằm trong Git.** `subscribers.yaml` chỉ còn dữ liệu giả (`example.com`). Danh sách thật để trong
   secret `SUBSCRIBERS_YAML`; workflow publish ghi đè file giả trong máy chạy (job build và notify), `report.py` đọc
   theo `SUBSCRIBERS_FILE`. `scripts/check_pii.py` chạy ở job `changes` của CI trên mọi PR: file người nhận chỉ được có
   email tên miền thử, file khác không được có địa chỉ hộp thư cá nhân (gmail, yahoo, outlook...).

## Phương án đã cân nhắc

- **OAuth2 client credentials (token ngắn hạn, có máy chủ cấp token).** Hoãn: đúng hướng về lâu dài nhưng cần thêm
  một máy chủ cấp token hoặc nhà cung cấp danh tính của trường. Khóa tĩnh có phạm vi + thu hồi + giới hạn + nhật ký
  giải quyết được bốn rủi ro trên với ít phần chạy hơn. Đổi sang OAuth2 sau không đổi hợp đồng nhiều (vẫn là Bearer).
- **Bên gọi ký `X-User-Email` (JWT do bên đó ký).** Hoãn: chứng minh được người dùng thật sự đã đăng nhập ở bên đó,
  nhưng mỗi bên phải quản lý khóa ký. Phạm vi khoa đã giới hạn thiệt hại khi một bên nói dối về người dùng.
- **Giới hạn lời gọi bằng Redis.** Chưa cần: cổng chạy một tiến trình. Khi chạy nhiều bản sau load balancer thì
  chuyển sang Redis như token bucket của Delivery Service (ADR 0017).
- **Mã hóa subscribers.yaml trong Git (SOPS + age).** Loại cho lúc này: thêm công cụ và khóa phải chia cho CI, trong
  khi danh sách thật sẽ chuyển hẳn sang Delivery Service (người nhận tự đăng ký, ADR 0016). Secret là đủ.

## Hệ quả

- Thêm một bên = quản trị cấp một khóa, không sửa code hay cấu hình. Đây là điều kiện để mở cho bên thứ hai.
- Bên tích hợp vẫn phải đăng nhập người dùng của họ; cổng tin `X-User-Email` trong phạm vi khóa. Báo cáo nên ghi rõ
  giới hạn này cùng hướng nâng cấp (JWT do bên gọi ký, OAuth2/SSO của trường).
- Giới hạn lời gọi trong bộ nhớ: khởi động lại cổng thì đếm lại từ đầu.
- **Lịch sử Git vẫn còn 2 email cũ.** Muốn xóa hẳn phải viết lại lịch sử (`git filter-repo`) rồi force-push mọi nhánh,
  và mọi bản clone cũ phải clone lại. Việc này không làm tự động; chủ repo quyết.
- Publish thật cần thêm secret `SUBSCRIBERS_YAML` (nội dung cùng dạng `curriculum/subscribers.yaml`); thiếu thì thông
  báo chỉ đi tới các địa chỉ giả.
