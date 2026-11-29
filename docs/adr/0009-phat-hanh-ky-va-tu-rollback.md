# 0009. Bản phát hành có manifest được ký, kiểm tra sau deploy và tự rollback

- Trạng thái: Chấp nhận
- Ngày: 2026-11-27

## Bối cảnh

Trước đây publish chạy một chiều: build, deploy lên Pages, rồi gửi thông báo ngay. Không bước nào đọc lại trang thật để biết nó có đúng là bản vừa build hay không. Nếu deploy hỏng (file thiếu, CDN giữ bản cũ, artifact bị sửa), sinh viên vẫn nhận email trỏ tới một trang sai, và muốn quay lại bản trước thì phải build lại từ một commit cũ bằng công cụ mới, không chắc ra đúng file cũ.

Ngoài ra không có cách nào để người ngoài (phòng đào tạo, kiểm định) xác nhận một file JSON hoặc PDF họ cầm đúng là do trường phát hành.

## Quyết định

1. **Build một lần, ký manifest.** Job `build` tạo `release-manifest.json` liệt kê SHA-256 của mọi file trên trang, kèm tag và commit, rồi ký bằng Sigstore (keyless: danh tính là workflow `curriculum-publish.yml` trên đúng tag, không có khóa để lộ). Trang đã build được đóng gói thành `<tag>.site.tar.gz`; cả ba file được đính vào GitHub Release.
2. **Kiểm tra sau deploy.** Job `verify` kiểm tra chữ ký, rồi đọc lại trang thật qua HTTP: `release-manifest.json` phải là của bản này, từng file phải khớp SHA-256, `<ngành>.json` đúng phiên bản, PDF là PDF, trang công khai không chứa email.
3. **Chỉ thông báo khi trang đúng.** `notify` và `wordpress` chỉ chạy khi `verify` xanh.
4. **Tự rollback.** `verify` đỏ thì Release bị đánh dấu pre-release (bản lỗi), job `incident` mở issue sự cố và gọi `curriculum-rollback.yml`. Rollback chọn Release tốt gần nhất (không phải pre-release, có đủ asset), kiểm tra chữ ký và từng file, deploy lại đúng các file đó, rồi kiểm tra lại trang thật và ghi kết quả cùng thời gian khôi phục vào issue.
5. Rollback chạy trên nhánh `main` nên environment `github-pages` cho thêm `main` (Terraform, `pages_rollback`). Rollback chỉ deploy file đã ký của một bản cũ, không build gì từ `main`.

## Phương án đã cân nhắc

- **Build lại từ tag cũ khi cần rollback:** đơn giản nhưng không bảo đảm ra đúng file cũ (công cụ, thư viện, dữ liệu git đã khác), và không chứng minh được gì.
- **cosign CLI thay cho sigstore-python:** tương đương; chọn sigstore-python vì cài bằng pip cùng các công cụ Python khác và kiểm tra được danh tính workflow GitHub (`verify github`).
- **GitHub artifact attestations:** với repo private cần gói Enterprise.
- **Môi trường staging riêng rồi mới đẩy lên Pages thật:** GitHub Pages chỉ có một site cho mỗi repo; để sau, khi có máy chủ (ADR 0008).

## Hệ quả

- Mỗi bản phát hành truy vết được: tag → commit → manifest → chữ ký trên sổ công khai Rekor. Ai cũng kiểm tra được file mình cầm.
- Sinh viên không nhận thông báo về một trang sai.
- Có số liệu cho tỷ lệ phát hành lỗi và thời gian khôi phục (issue sự cố ghi thời điểm phát hiện và thời điểm khôi phục).
- Chữ ký ghi vào sổ công khai của Sigstore, trong đó có tên repo và workflow (không có nội dung file). Repo đang private nhưng Pages đã công khai tên repo nên chấp nhận được.
- Bản phát hành trước khi có thay đổi này không có `site.tar.gz` nên không thể làm đích rollback; sau một lần phát hành thành công là có.
- Publish chậm thêm khoảng một phút (ký, tải lại khoảng 70 file).

## Sự cố đầu tiên (2026-11-29)

Lần phát hành thật đầu tiên sau khi có quyết định này (`cs-2026.7`, `ce-2026.7`) bị báo lỗi, dù trang đã deploy đúng.

- **Nguyên nhân:** job `verify` đặt `working-directory: curriculum` nhưng tải artifact `release-files` vào thư mục gốc repo. Bước `uses:` không theo `defaults.run.working-directory`, nên lệnh kiểm tra chữ ký không thấy `release-files/<tag>.manifest.json`. CI chưa bắt được vì publish chỉ chạy trên tag.
- **Hệ thống phản ứng đúng như thiết kế:** không gửi thông báo, đánh dấu `ce-2026.7` là pre-release, mở issue sự cố (#81, #83), gọi rollback. Rollback báo "không có bản tốt có đủ file", vì chưa có bản nào phát hành thành công sau khi có manifest. Trang vẫn là bản vừa deploy, nội dung đúng.
- **`cs-2026.7` bị hủy:** hai bản được merge cùng lúc. Run rollback vào cùng hàng đợi `pages` và thay chỗ run `cs-2026.7` đang chờ.
- **Sửa:** đặt `path: curriculum/release-files`; thêm `scripts/check_workflow_paths.py` vào job `curriculum` của CI để bắt lỗi kiểu này trên mọi workflow.
- **Bài học:** chạy publish trên một tag sẽ dùng workflow ở chính tag đó, nên bản sửa chỉ có tác dụng với tag mới. Phải phát hành từng ngành một, chờ xong mới phát hành ngành tiếp theo.
