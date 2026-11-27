# 0011. Delivery Service chạy trên một máy Azure, dựng bằng Terraform, cài bằng Ansible

- Trạng thái: Chấp nhận
- Ngày: 2026-11-27

## Bối cảnh

Delivery Service (ADR 0006) mới chỉ chạy trong CI. Publish đã biết gửi qua dịch vụ khi có biến `DELIVERY_URL` (ADR 0010), nhưng chưa có máy nào để chạy dịch vụ thật. ADR 0008 đã chọn một VPS chạy Docker Compose thay cho Kubernetes.

Yêu cầu: không tốn tiền ngoài credit sinh viên, gửi được email (SMTP 587), có HTTPS, dựng lại được từ đầu chỉ bằng code, và không lưu mật khẩu đám mây trên GitHub.

## Quyết định

1. **Nơi chạy: Azure for Students.** Không cần thẻ, 100 USD credit, máy B1s nằm trong nhóm miễn phí 12 tháng. Azure chỉ chặn cổng 25, nên SMTP 587 dùng được.
2. **Hạ tầng bằng Terraform** (`infra/terraform/azure`): nhóm tài nguyên, mạng, NSG chỉ mở 22/80/443, IP tĩnh có tên miền `*.cloudapp.azure.com` miễn phí, máy Ubuntu 24.04. State trên HCP Terraform như ADR 0007, workspace riêng. Plan trên PR, apply khi merge.
3. **Đăng nhập Azure bằng OIDC qua Managed Identity**, không dùng App Registration (tenant trường thường cấm sinh viên tạo) và không dùng client secret. Federated credential chỉ tin token của repo này trên `main` và trên PR.
4. **Cài đặt bằng Ansible** (`infra/ansible`), ba role: `base` (cập nhật, tường lửa, fail2ban, swap, tự vá bảo mật), `docker`, `delivery`. Thay cho script `infra/vps/setup.sh` chạy một lần.
5. **Build một lần, chạy đúng image đó.** Workflow `delivery-deploy.yml` build image, đẩy lên GHCR với tag là commit, quét Trivy, rồi Ansible kéo image về máy bằng `GITHUB_TOKEN` ngắn hạn của job (đăng xuất ngay sau đó). Máy chủ không có mã nguồn, không build.
6. **Tự quay về bản cũ.** Ansible ghi image đang chạy vào `/opt/delivery/IMAGE`. Bản mới không qua `docker compose up --wait` và `/healthz` thì khối `rescue` chạy lại image cũ, rồi báo lỗi để workflow đỏ. Quay về bằng tay: chạy workflow với `image_tag` là commit cũ.
7. **HTTPS bằng Caddy** đứng trước API, tự xin chứng chỉ Let's Encrypt. API, Postgres, Redis chỉ nghe trong máy. `/metrics` không mở ra ngoài.
8. **CI chạy chính playbook đó trên runner** (`-c local`, `DOMAIN=localhost`): deploy bản tốt phải lên, deploy bản hỏng phải tự quay về bản tốt. Nhờ vậy role `delivery` được test ở mỗi PR mà không cần máy thật.

## Phương án đã cân nhắc

- **DigitalOcean / Vultr:** đơn giản hơn nhưng cần thẻ, và DigitalOcean chặn SMTP với tài khoản mới.
- **Azure Container Apps hoặc App Service:** không phải quản lý máy, nhưng Postgres và Redis managed vượt credit sinh viên, và mất phần Ansible/vận hành máy chủ mà đề tài muốn trình bày.
- **cloud-init thay cho Ansible:** chỉ chạy lúc tạo máy; mỗi lần ra bản mới vẫn cần một cách deploy và rollback. Ansible làm được cả hai và chạy lại nhiều lần không đổi kết quả.
- **Watchtower tự kéo image mới:** không có healthcheck trước khi coi là xong, không rollback, không có log trong Actions.
- **Kubernetes (k3s) + Argo CD:** đã loại ở ADR 0008.

## Hệ quả

- Dựng lại toàn bộ từ đầu: chạy Terraform Azure rồi Delivery deploy, khoảng 10 phút.
- Mỗi bản dịch vụ truy vết được: commit → image trên GHCR → lần chạy Delivery deploy.
- Một máy, một vùng: máy chết thì dịch vụ dừng. Publish vẫn gửi được vì `send_notifications.sh` tự chuyển sang gửi thẳng khi dịch vụ không trả lời (ADR 0010).
- Sao lưu Postgres mỗi đêm nằm trên cùng máy: đủ cho lỗi dữ liệu, không đủ khi mất máy. Dữ liệu nguồn (người nhận, phiên bản) vẫn nằm trong Git nên nạp lại được, chỉ mất nhật ký gửi.
- Đổi `DELIVERY_POSTGRES_PASSWORD` sau lần chạy đầu sẽ làm dịch vụ không vào được Postgres (Postgres chỉ đọc mật khẩu lúc khởi tạo).
- Thêm chi phí khoảng 3-4 USD/tháng cho IP tĩnh, trừ vào credit.
