# 0018. Nhúng cổng web vào web trường: trang công khai chỉ đọc, danh sách web được phép

- Trạng thái: Chấp nhận (khung; nâng cấp sau)
- Ngày: 2026-12-13
- Người viết code: Claude (theo yêu cầu của SON)

## Bối cảnh

SON (13/12): hệ thống sẽ được ghép vào web interactive curriculum của nhóm, và cổng web phải nhúng được vào nhiều loại
web trường khác nhau (web khoa WordPress, web trường, trang tuyển sinh...). Hiện cổng web chỉ có trang cần đăng nhập,
và không đặt header nào về nhúng: bất kỳ web nào cũng đặt được cổng web vào iframe, kể cả trang có nút **Phát hành**
(nguy cơ clickjacking).

Hai ràng buộc của trình duyệt:

- **Cookie bên thứ ba bị chặn** (Safari, Firefox mặc định; Chrome đang siết). Cổng web nằm trong iframe trên web khác
  thì cookie đăng nhập thường không được gửi, nên công cụ soạn và duyệt nhúng vào web khác sẽ đăng xuất liên tục.
- **Chống clickjacking** cần `Content-Security-Policy: frame-ancestors` (và `X-Frame-Options` cho trình duyệt cũ).

## Quyết định

1. **Tách hai vai.** Phần *xem* (lộ trình ngành, hỏi đáp) là trang công khai dưới `/nhung/...`: không cần đăng nhập,
   không có thanh bên, chỉ đọc dữ liệu trên nhánh main (phát hành = merge, nên đó là bản đã phát hành), chỉ các ngành
   thuộc khoa đang hoạt động. Phần *soạn và duyệt* không nhúng: web khác chỉ đặt link mở cổng web ở tab riêng.
2. **Danh sách web được phép** `PORTAL_EMBED_ORIGINS` (cho phép dạng `https://*.hcmiu.edu.vn`, bỏ qua mục sai như `*`).
   Trang `/nhung/...` trả `frame-ancestors 'self' <danh sách>`; mọi trang khác trả `frame-ancestors 'none'` và
   `X-Frame-Options: DENY`.
3. **Cách nhúng:** một dòng `<script src="<cổng>/static/embed.js" data-view="nganh/cs" async>`. Script tạo iframe;
   trang trong khung báo chiều cao qua `postMessage` (chỉ một con số), script cha chỉ nhận tin từ đúng origin và đúng
   khung đó. Web không cho chèn script thì dùng thẻ iframe thường. Trang **Nhúng vào web khác** trong cổng web tạo sẵn
   đoạn mã cho từng ngành.
4. **Web interactive curriculum của nhóm** ghép theo dữ liệu, không theo iframe: đọc JSON trên Pages
   (cùng nguồn mà dịch vụ AI đọc) và API AI (`contracts/ai-api.yaml`) để vẽ bằng giao diện của chính nó; cần chỗ
   nào chưa làm kịp thì nhúng `/nhung/...` tạm.

## Phương án đã cân nhắc

- **Nhúng cả cổng web (kể cả soạn, duyệt) bằng cookie `SameSite=None; Secure`:** hỏng trên Safari/Firefox vì cookie
  bên thứ ba bị chặn, và mở rộng bề mặt CSRF/clickjacking cho nút Phát hành. Không chọn.
- **Web component / thư viện JS vẽ trực tiếp trong trang cha:** không bị giới hạn iframe, nhưng CSS của web trường lẫn
  vào và phải lo CORS cho API. Để dành cho bản nâng cấp nếu cần giao diện hoà vào web trường.
- **oEmbed:** chỉ WordPress và vài CMS hiểu; có thể thêm sau trên cùng các trang `/nhung/...`.

## Hệ quả

- Trang duyệt và phát hành không còn bị nhúng ở đâu được (kể cả chính cổng web).
- Hỏi đáp công khai gọi dịch vụ AI không cần đăng nhập: chi phí đã có trần `AI_MAX_USD_PER_DAY` (hết thì trả lời theo
  mẫu, ADR 0015). Nâng cấp sau: giới hạn số câu theo IP, hoặc chỉ bật hỏi đáp cho web trong danh sách.
- Nâng cấp sau: chọn màu và ngôn ngữ theo tham số (`?theme=`, tiếng Anh), trang môn học chỉ đọc, oEmbed, đăng nhập
  một lần (SSO) với web interactive curriculum khi web đó có hệ thống tài khoản.
- Kiểm tra: `services/portal/tests/test_embed.py` (header từng loại trang, không lộ ngành của khoa chưa hoạt động,
  bản nháp không hiện ra ngoài, hỏi đáp, đọc danh sách web được phép).
