# 0021. Cổng bảo mật trong CI, ghim action theo SHA, giới hạn hỏi đáp công khai theo IP

- Trạng thái: Chấp nhận
- Ngày: 2026-12-16
- Người viết code: Claude (theo yêu cầu của SON, tiếp theo ADR 0020: mục 3 và 4 trong danh sách lỗ hổng bảo mật)

## Bối cảnh

Sau ADR 0020 còn hai nhóm lỗ hổng:

- **CI không chặn lỗi bảo mật.** `ci-ok` kiểm tra đúng sai của chức năng nhưng không có bước nào tìm bí mật bị commit,
  lỗi bảo mật trong code Python hay lỗi trong chính các workflow (nơi giữ secret SMTP, Telegram, Zalo...). 73 chỗ dùng
  action ghim theo tag (`actions/checkout@v7`): chủ action, hoặc kẻ chiếm được tài khoản của họ, dời tag sang commit
  khác là workflow chạy code mới đó với secret của dự án (kiểu sự cố tj-actions/changed-files, 3/2025).
- **Hỏi đáp công khai `/nhung/hoi-dap` không giới hạn.** Trang không cần đăng nhập, nhúng vào web trường, mỗi câu hỏi
  gọi mô hình AI tốn tiền. Dịch vụ AI có trần chi tiêu mỗi ngày (`AI_MAX_USD_PER_DAY`), nên một máy gửi liên tục sẽ
  tiêu hết ngân sách trong ngày và mọi người khác chỉ còn câu trả lời mẫu.

## Quyết định

1. **Job `security` trong CI, chạy trên mọi PR, nằm trong `ci-ok`:**
   - **gitleaks** quét **toàn bộ lịch sử Git** (`fetch-depth: 0`), in đã che bí mật (`--redact`). Cài bằng
     `go install ...@v8.30.1`: mã nguồn được đối chiếu với sum.golang.org, không tải file chạy sẵn không kiểm.
     Phát hiện đã xem là không phải bí mật thật (token giả trong test) ghi fingerprint vào `.gitleaksignore` kèm lý do.
   - **Bandit** từ mức medium trên `services`, `curriculum/tools`, `scripts` (trừ test). 12 phát hiện lúc bật đã xem
     từng cái và đánh dấu `# nosec`: 10 × B310 (`urlopen` với URL từ cấu hình của quản trị, secret hoặc dòng lệnh;
     webhook của khoa đã qua danh sách host cho phép trong `services/delivery/app/accounts.py`), 2 × B608 (câu SQL
     ghép từ hằng số trong code, giá trị luôn truyền bằng tham số).
   - **zizmor** từ mức medium trên toàn repo (workflow + `dependabot.yml`), có token để chạy cả các kiểm tra trực tuyến
     (commit giả mạo, action có lỗ hổng đã biết).
   - **`actions/checkout` không giữ token** (`persist-credentials: false`) ở mọi job, trừ 3 job cần git dùng token:
     tạo tag (`curriculum-autotag`), đẩy nhánh yêu cầu (`curriculum-requests`) và job `changes` của CI
     (`dorny/paths-filter` dùng `git fetch` trên sự kiện push). Ba chỗ này ghi `# zizmor: ignore[artipacked]`.
     (Khi action còn ghim theo tag, zizmor xếp lỗi này mức low; ghim theo SHA thì nó không biết phiên bản nên xếp medium.)
   - **`scripts/pin_actions.py --check`**: mọi `uses:` phải là SHA 40 ký tự, tên phiên bản để ở chú thích
     (`actions/checkout@<sha> # v7`). Chạy không có `--check` thì script tự tra SHA qua GitHub API và sửa file.
2. **Dependabot**: thêm `cooldown` 7 ngày cho mọi hệ sinh thái (không kéo ngay bản vừa ra, thời gian mà bản bị chiếm
   quyền thường bị phát hiện và gỡ), thêm pip + Docker của `services/portal` (trước đây bị sót) và pip của
   `scripts` (phiên bản công cụ quét). Dependabot cập nhật được cả SHA lẫn chú thích phiên bản.
3. **Giới hạn hỏi đáp công khai**: `POST /nhung/hoi-dap` tính theo IP, mặc định 5 câu/phút (IPv6 gộp theo dải /64,
   vì một máy thường có cả dải và đổi địa chỉ trong dải rất dễ), cộng trần chung 60 câu/phút cho cả cổng (nhiều máy
   cùng lúc). Vượt thì 429 + `Retry-After`, trang vẫn hiện trong iframe với câu "Bạn hỏi nhanh quá...", không gọi AI.
   Cấu hình: `PORTAL_ASK_PER_IP_PER_MIN`, `PORTAL_ASK_TOTAL_PER_MIN` (0 = tắt). Trang hỏi đáp sau đăng nhập không
   giới hạn (người dùng đã biết là ai). Bộ đếm dùng chung `app/ratelimit.py` với giới hạn khóa của Release API;
   khóa không còn lời gọi trong cửa sổ bị dọn định kỳ để bộ nhớ không phình theo số IP lạ.

## Phương án đã cân nhắc

- **gitleaks-action / tải file chạy sẵn.** gitleaks-action cần giấy phép cho repo của tổ chức; tải file chạy sẵn thì
  phải tự giữ checksum. `go install` có kiểm tra checksum sẵn, đổi lại tốn khoảng 1 phút biên dịch.
- **CodeQL / Semgrep.** Mạnh hơn Bandit nhưng nặng hơn nhiều, CodeQL trên repo riêng tư cần GitHub Advanced Security.
  Bandit đủ cho code Python cỡ dự án và chạy vài giây.
- **Giới hạn hỏi đáp ở proxy (Caddy) hoặc Redis.** Cổng chạy một tiến trình nên bộ nhớ là đủ; chạy nhiều bản sau load
  balancer thì chuyển sang Redis như token bucket của Delivery Service (ADR 0017).
- **CAPTCHA.** Loại: làm phiền người hỏi thật, cần dịch vụ ngoài, và giới hạn theo IP + trần chung đã chặn đúng rủi ro
  "tiêu hết ngân sách AI".

## Hệ quả

- PR nào commit bí mật, thêm action theo tag, viết code Python có lỗi bảo mật mức medium trở lên, hay viết workflow
  có lỗi mà zizmor xếp từ medium trở lên, đều làm `ci-ok` đỏ. Phát hiện sai thì ghi lý do ngay tại chỗ (`# nosec Bxxx`, `.gitleaksignore`), để người
  review thấy.
- Cổng đứng sau proxy: địa chỉ thật lấy từ `X-Forwarded-For` chỉ khi proxy nằm trong `FORWARDED_ALLOW_IPS` của
  uvicorn (mặc định 127.0.0.1). Proxy ở máy khác mà không đặt biến này thì mọi người chung một IP và chỉ được 5
  câu/phút cho cả trường.
- Khởi động lại cổng thì bộ đếm về 0.
- Lịch sử Git vẫn còn 2 email cũ (ADR 0020); gitleaks không coi email là bí mật nên không báo, `check_pii.py` chỉ kiểm
  bản hiện tại.
