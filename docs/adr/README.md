# Quyết định kiến trúc (ADR)

Mỗi file ghi một quyết định lớn: bối cảnh lúc quyết, lựa chọn, các phương án bị loại và cái giá phải trả. Quyết định đổi thì viết ADR mới và đánh dấu ADR cũ là "Bị thay bởi", không sửa nội dung cũ.

| Số | Quyết định | Trạng thái |
|---|---|---|
| [0001](0001-curriculum-as-code.md) | Chương trình đào tạo là dữ liệu YAML trong Git, phát hành bằng tag | Chấp nhận |
| [0002](0002-monorepo-ci-ok.md) | Một repo cho cả nhóm, CI theo thư mục, một check bắt buộc `ci-ok` | Chấp nhận |
| [0003](0003-phat-hanh-tinh-tren-pages.md) | Phát hành thành trang tĩnh trên GitHub Pages, không dùng WordPress làm kênh chính | Chấp nhận |
| [0004](0004-luat-python-va-rego.md) | Luật kiểm tra viết bằng cả Python và Rego, CI so hai bản | Chấp nhận |
| [0005](0005-issue-form-cho-nguoi-khong-dung-git.md) | Người không biết Git sửa qua issue form, bot mở PR | Chấp nhận |
| [0006](0006-outbox-va-redis-streams.md) | Dịch vụ gửi tin dùng outbox trong Postgres và Redis Streams | Chấp nhận, nối vào publish ở 0010 |
| [0007](0007-terraform-cho-cau-hinh-github.md) | Cài đặt repo GitHub quản lý bằng Terraform, state trên HCP Terraform | Chấp nhận |
| [0008](0008-chua-dung-kubernetes.md) | Chưa dùng Kubernetes; một VPS chạy Compose | Chấp nhận |
| [0009](0009-phat-hanh-ky-va-tu-rollback.md) | Bản phát hành có manifest được ký, kiểm tra sau deploy và tự rollback | Chấp nhận |
| [0010](0010-publish-gui-qua-delivery-service.md) | Publish gửi thông báo qua Delivery Service, gửi thẳng làm dự phòng | Chấp nhận |
| [0011](0011-delivery-service-tren-azure.md) | Delivery Service chạy trên một máy Azure, dựng bằng Terraform, cài bằng Ansible | Chấp nhận |
| [0012](0012-dong-bo-va-doi-soat.md) | Đồng bộ hệ thống đích (LMS, Pages) bằng đối soát, không rollback khi đích sập | Chấp nhận |
| [0013](0013-doi-soat-wordpress.md) | Website WordPress của trường được đối soát bằng workflow định kỳ, không ghi đè sửa tay | Chấp nhận |
| [0014](0014-cong-web-cho-nguoi-khong-biet-code.md) | Cổng web cho người không biết code; Git vẫn là nơi lưu, CI vẫn là người gác | Chấp nhận |
| [0015](0015-ai-chi-viet-chu.md) | AI chỉ viết chữ từ dữ liệu đã có, luôn có bộ kiểm và câu mẫu dự phòng | Chấp nhận |
| [0016](0016-phan-phoi-theo-dang-ky-va-tai-khoan-kenh-cua-khoa.md) | Phân phối theo đăng ký: chủ đề, xác nhận hai bước, bản tin tuần, tài khoản kênh của từng khoa | Chấp nhận |
| [0017](0017-chiu-tai-uu-tien-token-bucket-circuit-breaker.md) | Chịu tải: ưu tiên tin, token bucket theo tài khoản, circuit breaker theo khoa và kênh | Chấp nhận |
| [0018](0018-nhung-cong-web-vao-web-truong.md) | Nhúng cổng web vào web trường: trang công khai chỉ đọc, danh sách web được phép, công cụ soạn không nhúng | Chấp nhận |
| [0019](0019-release-api-cho-web-nhom.md) | Release API cho web nhóm: giao diện kéo thả thuộc web, phát hành thuộc DevOps | Chấp nhận, mục 2 thay bởi 0020 khi chạy thật |
| [0020](0020-khoa-rieng-cho-tung-ben-tich-hop.md) | Mỗi bên tích hợp một khóa riêng có phạm vi khoa; email thật không nằm trong Git | Chấp nhận |
| [0021](0021-cong-bao-mat-trong-ci-va-gioi-han-hoi-dap.md) | Cổng bảo mật trong CI (gitleaks, Bandit, zizmor), ghim action theo SHA, giới hạn hỏi đáp công khai theo IP | Chấp nhận |
| [0022](0022-git-la-nguon-chuan-db-chi-giu-trang-thai.md) | Git là nguồn chuẩn duy nhất của nội dung; DB chỉ giữ trạng thái quy trình và phân phối | Chấp nhận |
| [0023](0023-chien-dich-noi-dung.md) | Chiến dịch nội dung: một nội dung chia thành nhiều bài, đăng dần theo lịch qua các kênh của khoa | Chấp nhận |
| [0024](0024-du-an-mot-nguoi.md) | Dự án một người: bỏ khung web nhóm `apps/web`, SON phụ trách toàn bộ repo | Chấp nhận |

Mẫu cho ADR mới:

```markdown
# NNNN. Tên quyết định

- Trạng thái: Đề xuất | Chấp nhận | Bị thay bởi NNNN
- Ngày: YYYY-MM-DD

## Bối cảnh
## Quyết định
## Phương án đã cân nhắc
## Hệ quả
```
