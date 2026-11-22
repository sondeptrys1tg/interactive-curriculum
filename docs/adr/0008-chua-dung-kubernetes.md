# 0008. Chưa dùng Kubernetes; một VPS chạy Compose

- Trạng thái: Chấp nhận
- Ngày: 2026-11-20

## Bối cảnh

Đề tài DevOps hay được kỳ vọng có Kubernetes. Thành phần duy nhất cần chạy liên tục là dịch vụ gửi tin: vài container, tải theo đợt khi phát hành (vài nghìn tin), không cần tự co giãn.

## Quyết định

- Chạy dịch vụ gửi tin (và sau này Prometheus, Grafana) bằng Docker Compose trên một VPS.
- Máy tạo bằng Terraform, cài đặt bằng Ansible, triển khai bằng Actions có healthcheck và quay về bản trước.
- Xem lại quyết định này khi cần nhiều máy, nhiều môi trường, hoặc nhiều khoa chạy chung.

## Phương án đã cân nhắc

- **k3s một máy + Argo CD:** học được GitOps, nhưng thêm nhiều thành phần phải vận hành mà không tăng độ tin cậy trên một máy.
- **Dịch vụ quản lý (AKS, GKE):** tốn tiền vượt credit sinh viên.

## Hệ quả

- Ít thành phần, dễ giải thích, chi phí trong credit sinh viên.
- Một máy là một điểm hỏng; chấp nhận được vì dịch vụ có đường lùi gửi thẳng và outbox giữ tin khi máy khởi động lại.
