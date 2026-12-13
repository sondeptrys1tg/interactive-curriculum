# 0012. Đồng bộ hệ thống đích bằng đối soát, không rollback khi đích sập

- Trạng thái: Chấp nhận
- Ngày: 2026-11-28

## Bối cảnh

Phát hành một phiên bản chương trình đào tạo không chỉ là đưa trang lên Pages và gửi thông báo. Các hệ thống khác của trường (LMS, hệ thống đăng ký môn) cũng phải có phiên bản mới. Những hệ thống này nằm ngoài tầm kiểm soát của nhóm: có lúc bảo trì, có lúc bị người khác sửa tay.

Có hai cách xử lý khi một đích sập đúng lúc phát hành:

1. coi là phát hành lỗi và rollback;
2. coi phát hành vẫn thành công, rồi đưa đích về đúng phiên bản khi nó sống lại.

Bản blueprint 34 trang đề xuất Kafka và một "distributed sync" riêng. Bản đánh giá ngày 28/11 giữ ý tưởng đồng bộ theo từng đích và đối soát, nhưng bỏ Kafka.

## Quyết định

1. **Không rollback vì đích ngoài sập.** Rollback chỉ dành cho lỗi của chính bản phát hành (ADR 0009). LMS sập thì trang và thông báo vẫn đi, LMS bắt kịp sau.
2. **Trạng thái mong muốn, không phải tin nhắn.** Bảng `sync_targets` có một dòng cho mỗi cặp (đích, ngành), giữ phiên bản mong muốn. API ghi dòng này cùng giao dịch với outbox khi nhận sự kiện phát hành.
3. **Worker đối soát** (`app/sync.py`) lặp lại các bước: hỏi đích đang có bản nào, so với bản mong muốn, lệch thì đẩy, rồi hỏi lại để xác nhận. Đích lỗi thì thử lại theo backoff mũ, không có trạng thái `dead`: trạng thái mong muốn không đổi nên cứ thử tới khi khớp. Đích đã khớp vẫn được kiểm tra định kỳ để bắt lệch do sửa tay (`drift_count`).
4. **Bản cũ hơn không thắng bản mới.** Sự kiện của phiên bản thấp hơn bản đang mong muốn bị bỏ qua (so phiên bản bằng mảng số trong Postgres), nên sự kiện tới sai thứ tự không kéo LMS lùi.
5. **Hai kiểu đích.** `push` (LMS) thì đẩy được. `observe` (Pages) thì chỉ kiểm tra, vì đẩy Pages là việc của workflow publish. Pages lệch, ví dụ sau khi publish tự rollback, thì báo `waiting`.
6. **Không giữ khóa khi gọi mạng.** Worker nhận dòng bằng cách dời `next_check_at` thêm một khoảng lease rồi commit ngay. Kết quả chỉ ghi khi phiên bản mong muốn chưa đổi trong lúc gọi. Worker chết thì hết lease dòng tự tới hạn lại.
7. **Chỗ cho circuit breaker.** Mỗi đích có một breaker. Nếu có `app/breaker.py` (viết ngày 2026-12-13, xem ADR 0017) thì dùng, chưa có thì không chặn gì.

## Phương án đã cân nhắc

- **Kafka hoặc một hàng đợi riêng cho đồng bộ:** đồng bộ là trạng thái chứ không phải luồng sự kiện. Chỉ cần một bảng Postgres và một vòng lặp. Máy B1s chỉ có 1 GiB RAM.
- **Gửi đồng bộ như một tin trong outbox (thêm kênh `lms`):** tin quá số lần thử sẽ thành `dead`, và không bắt được việc LMS bị sửa tay sau khi đã gửi xong.
- **Workflow publish gọi thẳng LMS:** LMS sập thì job đỏ, phải chạy lại bằng tay. Không có ai kiểm tra lại sau đó.
- **Webhook từ LMS báo về khi có thay đổi:** phụ thuộc vào LMS hỗ trợ, và vẫn cần kiểm tra định kỳ phòng khi mất webhook.

## Hệ quả

- Đo được bằng số: số lần thử trong lúc đích sập, thời gian từ lúc sống lại tới lúc khớp, thời gian hội tụ `synced_at - desired_at`, số lần lệch. Có trong `GET /sync`, `/metrics` và Summary của CI (`tests/sync_e2e.py`).
- Thêm một tiến trình `sync` trong Compose, khoảng 40 MB RAM.
- Mỗi đích đã khớp bị gọi một lần mỗi `SYNC_RECHECK_SECONDS` (mặc định 5 phút). Với 4 ngành và 2 đích là khoảng 100 lần gọi mỗi giờ.
- Bộ chuyển đổi LMS hiện chỉ hiểu một REST API tối thiểu. Kết nối Moodle thật cần viết thêm một lớp trong `app/targets.py`.
