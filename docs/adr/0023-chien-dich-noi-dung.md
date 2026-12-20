# 0023. Chiến dịch nội dung: một nội dung chia thành nhiều bài, đăng dần theo lịch

- Trạng thái: Chấp nhận
- Ngày: 2026-12-20
- Người viết code: Claude (theo yêu cầu của SON, từ góp ý ở buổi họp 14/12)

## Bối cảnh

Đến nay mỗi lần phát hành chỉ gửi **một** đợt tin (ADR 0010, 0016). Buổi họp 14/12 gợi ý học cách các công ty làm email
marketing: từ một nội dung, khoa lên kế hoạch nhiều bài và đăng dần trong vài tuần đến vài tháng, mỗi bài một chủ đề
(điểm nổi bật, môn hot nhất ngành, môn nền tảng, cơ hội việc làm, môn có giá trị trong thời AI). Bên soạn soạn, bên kia
duyệt, chọn lịch một lần, rồi hệ thống tự đăng đúng giờ. Phần "đăng đúng giờ qua các kênh" là việc của delivery.

## Quyết định

1. **Hai bảng mới trong Delivery Service:** `campaigns` (khoa, ngành, người nhận, trạng thái `draft → scheduled → done`,
   hoặc `cancelled`, người tạo, người duyệt, người hủy) và `campaign_posts` (giờ đăng, tiêu đề, nội dung, link, trạng thái
   `waiting → released`, hoặc `cancelled`). Bài là tin nhắn, tức trạng thái phân phối, không phải dữ liệu chương trình,
   nên không trái ADR 0022 (chương trình vẫn chỉ nằm trong Git).
2. **Chọn người nhận lúc tới giờ, không chọn lúc duyệt.** Tiến trình `campaign` (cùng image, như `digest`) mỗi
   `CAMPAIGN_INTERVAL_SECONDS` lấy bài đã tới giờ (`FOR UPDATE SKIP LOCKED`), chọn người nhận, ghi tin vào outbox
   `deliveries` và đánh dấu bài `released` trong **cùng một giao dịch**. Từ đó relay, worker, thử lại, token bucket, tài
   khoản kênh của khoa dùng y như tin phát hành. Nhờ vậy người hủy nhận giữa chừng không nhận thêm, khoa đổi kênh thì
   bài sau đi kênh mới, và hủy chiến dịch chỉ là đổi trạng thái bài.
3. **Không gửi trùng:** `idem_key = campaign|<bài>|<kênh>|<người nhận>` (khóa UNIQUE sẵn có của outbox). Cột mới
   `deliveries.campaign_post_id` để đếm tin đã gửi/lỗi của từng bài.
4. **Tôn trọng lựa chọn của người nhận.** `group` = kênh chung của khoa (nhóm Telegram, Teams, Discord của ngành).
   `followers` = chỉ người đã chọn "mọi lần phát hành" của ngành, đã xác nhận, nhận ngay. Người chỉ muốn tin "liên quan
   tới môn của tôi" hoặc chọn bản tin tuần không nhận bài chiến dịch: đó là nội dung giới thiệu, không phải thay đổi của
   họ. Bài chiến dịch có ưu tiên thấp nhất (3), nên đợt phát hành chen vào lúc đó vẫn đi trước.
5. **Bốn mắt.** Người duyệt phải khác người tạo (dịch vụ tự chặn, cổng web chặn thêm theo vai trò khoa). Chưa duyệt thì
   tới giờ cũng không đăng; quá giờ mà chưa duyệt thì không duyệt được nữa (tránh cả loạt bài đi ngay một lúc). Giờ đăng
   phải ở tương lai và trong vòng một năm; tối đa 20 bài.
6. **Cổng web gợi ý, người viết.** Trang `/khoa/<mã>/chien-dich` gợi ý 1-10 bài cách đều N ngày từ dữ liệu thật (số học
   kỳ, tín chỉ, môn năm nhất, môn năm cuối). Phần hệ thống không biết (môn hot nhất, việc làm, AI) để chỗ trống
   `[Khoa điền: ...]` và cổng web không cho tạo khi còn chỗ trống đó.

## Phương án đã cân nhắc

- **Ghi sẵn mọi tin vào outbox với `next_attempt_at` = giờ đăng:** không cần tiến trình mới, nhưng danh sách người nhận
  bị "đóng băng" lúc duyệt (người đã hủy nhận vẫn nhận), và hủy chiến dịch phải xóa hàng nghìn dòng trong outbox.
- **Dùng công cụ marketing có sẵn (Mailchimp, Brevo campaigns):** chỉ lo email, trả phí theo số liên hệ, không có Zalo,
  Discord, tài khoản kênh của từng khoa, và tách khỏi danh sách người nhận đã có.
- **Chuỗi tin cá nhân theo hành vi (như email nhắc giỏ hàng):** buổi họp có nhắc, nhưng cần theo dõi hành vi người dùng
  (mở thư, bấm link), thêm dữ liệu cá nhân và đồng ý riêng. Để sau, nếu cần.
- **AI viết sẵn cả bài:** có thể thêm bằng `services/ai` (ADR 0015: AI chỉ viết chữ, người duyệt). Bản này để người của
  khoa viết, vì nội dung giới thiệu cần đúng sự thật của khoa.

## Hệ quả

- Thêm tiến trình `campaign` trong `compose.yaml`, `compose.test.yaml`, `compose.prod.yaml`.
- API quản trị mới: `POST /campaigns`, `GET /campaigns`, `GET /campaigns/{id}`, `POST /campaigns/{id}/approve`,
  `POST /campaigns/{id}/cancel`, `POST /campaigns/run`; `/metrics` có `delivery_campaign_posts{status}`.
- Chưa có trong Release API cho bên thứ ba (ADR 0019/0020); thêm khi có bên cần.
- Chưa sửa được bài sau khi tạo: muốn đổi thì hủy và tạo lại (ít trạng thái, dễ kiểm chứng).
- Test: `services/delivery/tests/test_campaign.py` (đơn vị), `tests/campaign_e2e.py` (Docker, chạy trong CI: bản nháp
  không tự đăng, người tạo không tự duyệt, đăng đúng thứ tự, đúng người, hủy giữa chừng, chạy lại không trùng, người
  hủy nhận trước giờ không nhận), portal `tests/test_campaigns.py`.
