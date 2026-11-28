# Terraform Azure: máy chủ cho Delivery Service

Thư mục này tạo **một máy Ubuntu 24.04 trên Azure** để chạy Delivery Service (`services/delivery`). Từ máy chủ này, mỗi lần publish sẽ gửi thông báo qua hàng đợi có ghi log, gửi lại khi lỗi và không gửi trùng (xem [ADR 0006](../../../docs/adr/0006-outbox-va-redis-streams.md) và [ADR 0011](../../../docs/adr/0011-delivery-service-tren-azure.md)).

Việc được chia làm ba phần:

| Phần | Công cụ | Làm gì | Khi nào chạy |
|---|---|---|---|
| Hạ tầng | Terraform (thư mục này) | Nhóm tài nguyên, mạng, tường lửa (22, 80, 443), IP tĩnh có tên miền `*.cloudapp.azure.com`, máy B1s | PR có đổi thư mục này: plan và comment. Merge: apply |
| Cài đặt trong máy | Ansible (`infra/ansible`) | Cập nhật hệ điều hành, tường lửa, fail2ban, swap, Docker; chép compose, tạo `.env` từ secret, kéo image, chạy, kiểm tra `/healthz`, tự quay về bản cũ nếu bản mới hỏng, sao lưu Postgres mỗi đêm | Workflow `Delivery deploy` |
| Phát hành phần mềm | GitHub Actions (`delivery-deploy.yml`) | Build image một lần, đẩy lên GHCR (tag = commit), quét Trivy, gọi Ansible, kiểm tra HTTPS từ ngoài vào | Merge có đổi `services/delivery` hoặc `infra/ansible` |

Không có mật khẩu Azure nào được lưu trên GitHub. Actions đăng nhập Azure bằng **OIDC**: GitHub cấp một token ngắn hạn cho đúng repo và nhánh, Azure tin token đó qua *federated credential*.

## Tài nguyên tạo ra

| Tài nguyên | Ghi chú |
|---|---|
| `ic-delivery-rg` | Nhóm tài nguyên. Xóa nhóm này là xóa hết |
| `ic-delivery-vnet`, subnet `default` | Mạng riêng `10.20.0.0/16` |
| `ic-delivery-nsg` | Chỉ mở 22 (SSH bằng khóa, không có mật khẩu), 80 và 443. Postgres, Redis, API không mở ra ngoài |
| `ic-delivery-ip` | IP tĩnh, tên miền `ic-delivery-xxxxxx.southeastasia.cloudapp.azure.com` (miễn phí, Caddy xin HTTPS cho tên này) |
| `ic-delivery-vm` | Ubuntu 24.04, `Standard_B1s` (1 vCPU, 1 GiB, có trong nhóm miễn phí 12 tháng), ổ 30 GB StandardSSD |

Chi phí: máy B1s và ổ đĩa nằm trong phần miễn phí của tài khoản sinh viên. IP tĩnh tốn khoảng 3-4 USD/tháng, trừ vào 100 USD credit. Tắt hẳn bằng cách xóa nhóm tài nguyên (xem cuối trang).

## Cài đặt một lần (khoảng 30 phút)

Cần: tài khoản **Azure for Students** (đăng ký bằng email trường tại https://azure.microsoft.com/free/students, không cần thẻ), và tài khoản HCP Terraform đã có từ phần [Terraform GitHub](../github/README.md).

### 1. Tạo danh tính cho GitHub Actions trên Azure

Dùng **Managed Identity** (danh tính do người dùng tạo) thay cho App Registration. Lý do: tenant của trường thường cấm sinh viên tạo App Registration, còn Managed Identity chỉ cần quyền trên subscription của mình, mà tài khoản sinh viên là Owner.

Vào https://portal.azure.com, bấm biểu tượng **Cloud Shell** (`>_`) ở thanh trên cùng, chọn **Bash**, rồi dán từng khối lệnh sau.

```bash
# Thông tin subscription
SUB=$(az account show --query id -o tsv)
TENANT=$(az account show --query tenantId -o tsv)
REPO=sondeptrys1tg/interactive-curriculum

# Đăng ký các dịch vụ cần dùng (tài khoản mới đôi khi chưa bật)
az provider register --namespace Microsoft.Compute
az provider register --namespace Microsoft.Network
az provider register --namespace Microsoft.ManagedIdentity

# Nhóm riêng cho danh tính, KHÔNG để Terraform quản lý (xóa máy không làm mất quyền đăng nhập)
az group create -n ic-github-rg -l southeastasia
az identity create -g ic-github-rg -n ic-github-actions
CLIENT_ID=$(az identity show -g ic-github-rg -n ic-github-actions --query clientId -o tsv)
PRINCIPAL_ID=$(az identity show -g ic-github-rg -n ic-github-actions --query principalId -o tsv)

# Quyền tạo tài nguyên trong subscription
az role assignment create --assignee-object-id "$PRINCIPAL_ID" --assignee-principal-type ServicePrincipal \
  --role Contributor --scope "/subscriptions/$SUB"

# Tin token của GitHub Actions: workflow chạy trên main, và workflow chạy cho PR
az identity federated-credential create -g ic-github-rg --identity-name ic-github-actions -n github-main \
  --issuer https://token.actions.githubusercontent.com --audiences api://AzureADTokenExchange \
  --subject "repo:$REPO:ref:refs/heads/main"
az identity federated-credential create -g ic-github-rg --identity-name ic-github-actions -n github-pr \
  --issuer https://token.actions.githubusercontent.com --audiences api://AzureADTokenExchange \
  --subject "repo:$REPO:pull_request"

# Ba giá trị cần chép sang GitHub
echo "AZURE_CLIENT_ID=$CLIENT_ID"; echo "AZURE_TENANT_ID=$TENANT"; echo "AZURE_SUBSCRIPTION_ID=$SUB"
```

Ba giá trị in ra ở cuối không phải là mật khẩu: chỉ token do GitHub cấp cho đúng repo này mới dùng được chúng.

### 2. Tạo workspace HCP Terraform

1. Vào https://app.terraform.io, mở Organization đã tạo cho Terraform GitHub.
2. **New → Workspace → CLI-Driven Workflow**, đặt tên `interactive-curriculum-azure`.
3. **Settings → General → Execution Mode = Local**, bấm **Save**. Bắt buộc: nếu để Remote, plan chạy trên máy của HCP, không có token OIDC của GitHub nên không đăng nhập được Azure.

Secret `TF_API_TOKEN` và biến `TF_CLOUD_ORGANIZATION` đã có từ Terraform GitHub, dùng chung.

### 3. Tạo khóa SSH cho việc deploy

Trên máy của bạn (PowerShell 7 hoặc Git Bash đều có `ssh-keygen`):

```bash
ssh-keygen -t ed25519 -C "github-actions-deploy" -f id_deploy -N ""
```

Ra hai file:

- `id_deploy.pub` (khóa công khai): đặt vào biến `VPS_SSH_PUBLIC_KEY`. Terraform cài nó vào máy.
- `id_deploy` (khóa bí mật): đặt vào secret `VPS_SSH_KEY`. Workflow deploy dùng nó để SSH vào máy. Đặt xong thì xóa file này khỏi máy, hoặc cất ở chỗ an toàn nếu muốn tự SSH vào.

### 4. Đặt biến và secret trên GitHub

Vào repo, **Settings → Secrets and variables → Actions**.

Tab **Variables**:

| Biến | Giá trị |
|---|---|
| `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID` | In ra ở bước 1 |
| `VPS_SSH_PUBLIC_KEY` | Nội dung `id_deploy.pub` (một dòng `ssh-ed25519 AAAA... github-actions-deploy`) |
| `AZURE_LOCATION` (tùy chọn) | Chỉ đặt nếu `southeastasia` báo lỗi chính sách, ví dụ `eastasia` hoặc `koreacentral` |
| `AZURE_VM_SIZE` (tùy chọn) | Chỉ đặt nếu B1s báo hết máy (`SkuNotAvailable`), ví dụ `Standard_B2ats_v2` |

Tab **Secrets**:

| Secret | Giá trị |
|---|---|
| `VPS_SSH_KEY` | Toàn bộ nội dung `id_deploy`, kể cả dòng `-----BEGIN...` và `-----END...` |
| `DELIVERY_POSTGRES_PASSWORD` | Chuỗi ngẫu nhiên, không có dấu `'`. **Không đổi sau lần deploy đầu**: Postgres chỉ đọc mật khẩu lúc tạo dữ liệu lần đầu |
| `DELIVERY_SECRET` | Chuỗi ngẫu nhiên: khóa HMAC ký sự kiện publish gửi sang dịch vụ |
| `DELIVERY_ADMIN_TOKEN` | Chuỗi ngẫu nhiên: token để nạp danh sách người nhận và xem trạng thái gửi |

Tạo chuỗi ngẫu nhiên bằng `openssl rand -hex 32` (Cloud Shell có sẵn). Các secret kênh gửi (`SMTP_*`, `MAIL_FROM`, `TELEGRAM_*`, `TEAMS_WEBHOOK_URL`) đã có từ khi làm publish, workflow dùng lại. Khi có LMS thật để đồng bộ ([ADR 0012](../../../docs/adr/0012-dong-bo-va-doi-soat.md)), thêm variable `LMS_URL` và secret `LMS_TOKEN`; chưa có thì bỏ qua, dịch vụ chỉ kiểm tra trang Pages. Azure chặn cổng 25, nên SMTP phải dùng 587 (Gmail và Brevo đều dùng 587).

### 5. Tạo máy

**Actions → Terraform Azure → Run workflow**, chọn nhánh `main`, tick **apply**, bấm **Run**. Khoảng 3 phút. Mở Summary của lần chạy, chép **Tên miền** (dạng `ic-delivery-xxxxxx.southeastasia.cloudapp.azure.com`).

Lần sau chỉ cần sửa file `.tf` qua PR: PR có comment plan, merge thì tự apply.

### 6. Deploy Delivery Service

1. Tạo biến `VPS_HOST` = tên miền vừa chép.
2. (Nên làm) ghim khóa máy chủ để workflow không phải tin khóa lần đầu thấy: chạy `ssh-keyscan <VPS_HOST>` trong Cloud Shell, dán kết quả vào secret `VPS_KNOWN_HOSTS`.
3. **Actions → Delivery deploy → Run workflow** trên `main`, để trống `image_tag`. Lần đầu khoảng 6-8 phút (cập nhật Ubuntu, cài Docker). Summary hiện `/healthz: {"ok":true}`.
4. Tạo biến `DELIVERY_URL` = `https://<VPS_HOST>`. Từ lần publish sau, thông báo đi qua dịch vụ. Muốn quay về gửi thẳng như cũ thì xóa biến này.

Kiểm tra bằng trình duyệt: `https://<VPS_HOST>/healthz`, hoặc `https://<VPS_HOST>/docs` để xem API.

## Vận hành

| Việc | Cách làm |
|---|---|
| Ra bản mới của dịch vụ | Merge PR có đổi `services/delivery` hoặc `infra/ansible`. Workflow build, quét, deploy. Bản mới không qua `/healthz` thì Ansible tự chạy lại image cũ, workflow đỏ kèm log |
| Quay về một bản cũ bằng tay | **Delivery deploy → Run workflow**, `image_tag` = commit (đầy đủ 40 ký tự) của bản muốn chạy. Không build lại |
| Xem log | SSH vào máy: `ssh -i id_deploy deploy@<VPS_HOST>`, rồi `cd /opt/delivery && sudo docker compose -f compose.yaml -f compose.prod.yaml logs --tail 100` |
| Sao lưu | Mỗi đêm 2h (giờ Việt Nam), `pg_dump` vào `/opt/delivery/backup`, giữ 7 ngày. Bản sao nằm trên cùng máy: đủ cho lỗi dữ liệu, không đủ nếu mất máy |
| Đổi tên miền, vùng, cỡ máy | Sửa biến (hoặc `variables.tf`) qua PR. Đổi vùng hoặc cỡ máy sẽ **tạo lại máy**: chạy Delivery deploy lại sau đó |
| Tắt hẳn, không tốn tiền | Cloud Shell: `az group delete -n ic-delivery-rg`. Xóa biến `DELIVERY_URL` để publish gửi thẳng. Muốn bật lại thì chạy lại bước 5 và 6 |

## Lỗi hay gặp

| Lỗi | Nguyên nhân và cách sửa |
|---|---|
| `AADSTS70021: No matching federated identity record found` | Subject sai. Workflow chạy trên nhánh khác `main` hoặc tên repo đổi. Xem lại bước 1 |
| `AuthorizationFailed` khi plan | Chưa gán quyền Contributor, hoặc vừa gán (đợi 5 phút rồi chạy lại) |
| `RequestDisallowedByAzure` / `RequestDisallowedByPolicy` | Tài khoản sinh viên không được tạo ở vùng này. Đặt biến `AZURE_LOCATION` sang vùng khác |
| `SkuNotAvailable` | Vùng hết loại máy B1s. Đặt `AZURE_VM_SIZE` hoặc đổi vùng |
| `Error: Invalid workspace` / không thấy state | Sai tên workspace, hoặc workspace chưa đặt **Execution Mode = Local** |
| Deploy báo `Permission denied (publickey)` | `VPS_SSH_KEY` không khớp `VPS_SSH_PUBLIC_KEY`, hoặc dán thiếu dòng BEGIN/END |
| Bước "Kiểm tra từ ngoài vào" lỗi lần đầu | Caddy chưa xin xong chứng chỉ HTTPS. Đợi 2 phút, chạy lại workflow. Nếu vẫn lỗi: kiểm tra cổng 80 mở (Let's Encrypt cần cổng 80) |
| Postgres `password authentication failed` | Đã đổi `DELIVERY_POSTGRES_PASSWORD` sau lần deploy đầu. Đặt lại giá trị cũ |

## Chạy Terraform ở máy (khi cần sửa nhanh)

```bash
az login
export ARM_SUBSCRIPTION_ID=<subscription id>
export TF_CLOUD_ORGANIZATION=<organization> TF_WORKSPACE=interactive-curriculum-azure
export TF_VAR_ssh_public_key="$(cat id_deploy.pub)"
terraform login          # lần đầu, để đọc state trên HCP
terraform init && terraform plan
```
