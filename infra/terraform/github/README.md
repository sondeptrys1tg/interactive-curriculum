# Terraform: cấu hình repo GitHub dưới dạng code

Trước đây, các cài đặt quan trọng của pipeline được bấm tay trong **Settings** của repo, như:

- ruleset bảo vệ `main` với check `ci-ok`;
- GitHub Pages và luật deploy của environment `github-pages`: tag `*-*.*` (phát hành) và nhánh `main` (rollback);
- quyền của `GITHUB_TOKEN` trong Actions.

Bấm tay thì không ai biết ai đã sửa gì, và lỡ sửa sai cũng không có PR nào để xem lại. Thư mục này đưa các cài đặt đó vào code, giống cách `curriculum/` đưa chương trình đào tạo vào code:

- muốn đổi cài đặt thì mở PR;
- CI chạy `terraform plan` và comment kết quả lên PR;
- merge thì `terraform apply`;
- mỗi thứ Hai, CI kiểm tra xem có ai sửa tay trên web không (drift) và mở issue nếu có.

## Quản lý những gì

| Tài nguyên | Cài đặt | Trước đây |
|---|---|---|
| `github_repository_ruleset.main` | `main`: không xóa, không force-push, phải qua PR (0 người duyệt), check `ci-ok` phải xanh (chỉ nhận check do GitHub Actions báo) | Bấm tay ngày 18/10, Terraform import lại |
| `github_repository_pages.site` | Pages build bằng GitHub Actions | Bấm tay, import |
| `github_repository_environment.pages` + `..._deployment_policy.pages_tags` | Environment `github-pages` chỉ cho deploy từ tag khớp `*-*.*` | Bấm tay, import |
| `..._deployment_policy.pages_rollback` | Cho workflow rollback (chạy trên `main`) deploy lại bản cũ đã ký | Tạo mới |
| `github_workflow_repository_permissions.this` | Quyền mặc định của `GITHUB_TOKEN` (`write`), cho Actions tạo và duyệt PR (bot yêu cầu curriculum cần) | Bấm tay, import |
| `github_repository_vulnerability_alerts.this`, `github_repository_dependabot_security_updates.this` | Bật cảnh báo lỗ hổng và PR vá lỗ hổng của Dependabot | Import |
| `github_issue_label.curriculum_request` | Nhãn `yeu-cau-curriculum` mà 3 issue form gắn vào | **Chưa có**: issue form ghi nhãn này nhưng repo chưa tạo, nên GitHub bỏ qua. Terraform tạo mới |
| `check "publish_secrets"` | Cảnh báo nếu thiếu secret mà workflow publish cần. Chỉ đọc **tên** secret, không đọc giá trị, nên giá trị không bao giờ vào state | Mới |

Cố ý **không** quản lý:

- `github_repository` (bản thân repo): tránh mọi khả năng lỡ tay xóa repo;
- giá trị secret: Terraform sẽ lưu giá trị đó dạng chữ thường trong state;
- ruleset cũ `gen-rules`: đang tắt, có thể xóa tay.

## File

| File | Nội dung |
|---|---|
| `versions.tf` | Phiên bản Terraform và provider `integrations/github ~> 6.13`. State lưu trên HCP Terraform |
| `variables.tf` | Tên repo, check bắt buộc, số người duyệt, mẫu tag Pages, quyền token, danh sách secret cần có |
| `main.tf` | Các tài nguyên ở bảng trên |
| `imports.tf` | Khối `import`: lần chạy đầu nhận quản lý những gì đã bấm tay, không tạo trùng |
| `outputs.tf` | Địa chỉ Pages, id ruleset |
| `changes.jq` | Đếm resource thật sự thay đổi trong plan, bỏ qua data source của khối `check` (luôn "đọc lại lúc apply" nên làm plan báo có thay đổi giả) |
| `../../../.github/workflows/terraform-github.yml` | Plan trên PR, apply khi merge, kiểm tra drift hằng tuần |

## Cài đặt một lần (khoảng 15 phút)

### 1. Tạo nơi lưu state: HCP Terraform (miễn phí)

Terraform cần một file state ghi lại những gì nó đang quản lý, và state phải nằm ở chỗ dùng chung, có khóa để hai lần chạy không ghi đè nhau. Gói Free của HCP Terraform đủ cho việc này.

1. Vào https://app.terraform.io, đăng ký tài khoản.
2. Tạo **Organization**, đặt tên ví dụ `ic-thesis`. Ghi lại tên này.
3. Tạo **Workspace**: chọn kiểu **CLI-Driven Workflow**, đặt tên `interactive-curriculum-github`.
4. Vào workspace, chọn **Settings → General**, đặt **Execution Mode = Local**, rồi bấm **Save**.
   Bắt buộc phải đặt Local: plan/apply chạy trên GitHub Actions, còn HCP chỉ giữ state.
5. Vào ảnh đại diện, chọn **Account settings → Tokens → Create an API token**. Đặt mô tả `github-actions` và thời hạn (ví dụ 1 năm). Copy token.

### 2. Tạo token GitHub cho Terraform

`GITHUB_TOKEN` của Actions không có quyền sửa cài đặt repo, nên cần một fine-grained personal access token (PAT) chỉ cho repo này.

1. GitHub → ảnh đại diện → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. Điền:
   - **Token name:** `terraform-interactive-curriculum`
   - **Expiration:** 90 ngày hoặc tùy chọn. Hết hạn thì tạo token mới và thay secret.
   - **Repository access:** Only select repositories → `interactive-curriculum`
3. **Repository permissions:**

   | Quyền | Mức | Dùng cho |
   |---|---|---|
   | Administration | Read and write | Ruleset, quyền Actions, tạo/sửa environment và luật tag, cảnh báo lỗ hổng |
   | Actions | Read-only | Đọc environment `github-pages` và luật tag của nó (GitHub xếp việc đọc environment vào quyền Actions) |
   | Pages | Read and write | Cài đặt Pages |
   | Issues | Read and write | Nhãn |
   | Secrets | Read-only | Kiểm tra tên secret |
   | Metadata | Read-only | Tự có |

4. Bấm **Generate token** và copy token.

Nếu plan báo `403 Resource not accessible by personal access token`, sửa token và thêm quyền còn thiếu. Không cần tạo token mới: vào **Fine-grained tokens**, chọn token, bấm **Edit**, thêm quyền rồi **Update**. Secret `TF_GITHUB_TOKEN` giữ nguyên.

### 3. Đưa token vào repo

Vào repo, chọn **Settings → Secrets and variables → Actions**:

- Tab **Secrets → New repository secret**:
  - `TF_API_TOKEN` = token HCP Terraform ở bước 1;
  - `TF_GITHUB_TOKEN` = PAT ở bước 2.
- Tab **Variables → New repository variable**:
  - `TF_CLOUD_ORGANIZATION` = tên organization ở bước 1;
  - nếu đặt tên workspace khác `interactive-curriculum-github`, thêm `TF_WORKSPACE`.

### 4. Chạy plan lần đầu và đọc kết quả

Vào PR Terraform, chọn tab **Checks**, mở workflow **Terraform GitHub** rồi bấm **Re-run all jobs**. Làm vậy vì lần chạy trước diễn ra khi chưa có secret, nên chỉ kiểm tra cú pháp. Chạy xong, PR có comment **Terraform plan: cấu hình GitHub**. Kết quả mong đợi:

```
Plan: 7 to import, 1 to add, 0 to change, 0 to destroy.
```

- **7 to import:** Terraform nhận quản lý 7 cài đặt đã bấm tay, không đổi gì.
- **1 to add:** nhãn `yeu-cau-curriculum`.
- Nếu plan có `to change`, cài đặt thật đang khác code. Đọc dòng `~` để biết khác ở đâu. Ví dụ, nếu quyền token đang là `read` thì sửa `workflow_token_permissions` trong `variables.tf` cho khớp. Cũng có thể là Dependabot security updates đang tắt, và plan sẽ bật lên: điều này là mong muốn.
- Cuối plan có thể có `Warning: Check block assertion failed ... Thiếu secret ...`. Đây chỉ là nhắc nhở (ví dụ thiếu `TEAMS_WEBHOOK_URL`), không chặn apply.

### 5. Merge để apply

Merge PR. Workflow chạy lại trên `main`, plan rồi apply. Kiểm tra:

- tab **Actions → Terraform GitHub**: bước **Apply** xanh, có `Apply complete! Resources: 7 imported, 1 added`;
- HCP Terraform → workspace → **States**: có một state mới;
- repo → **Issues → Labels**: có nhãn `yeu-cau-curriculum`.

Từ đây, issue mới tạo bằng form sẽ được gắn nhãn này.

## Thử nghiệm để đưa vào báo cáo

**A. Phát hiện sửa tay (drift).**

1. Vào **Issues → Labels**, sửa màu nhãn `yeu-cau-curriculum`.
2. Vào **Actions → Terraform GitHub → Run workflow**, không chọn ô apply, rồi bấm **Run**.
3. Kết quả: job báo đỏ, và có issue **"Cấu hình GitHub bị lệch so với Terraform"** kèm plan chỉ ra màu bị đổi.
4. Chạy lại workflow, lần này chọn ô **apply**: màu được đưa về như code.
5. Chạy thêm một lần không chọn apply: không còn lệch, issue tự đóng.

Mỗi thứ Hai, workflow tự chạy bước 2.

**B. Đổi cài đặt bằng PR (ví dụ DevSecOps).** Mọi workflow trong repo đã khai báo `permissions:` riêng, nên có thể hạ quyền mặc định của `GITHUB_TOKEN` xuống `read` (nguyên tắc quyền tối thiểu).

1. Tạo nhánh mới, sửa `workflow_token_permissions` thành `"read"` trong `variables.tf`, rồi mở PR.
2. Comment plan trên PR chỉ ra đúng một thay đổi: `default_workflow_permissions: "write" -> "read"`.
3. Merge để áp dụng.

Nhìn vào lịch sử Git, ai cũng biết ai đổi, khi nào và vì sao.

**C. Bảo vệ main hoạt động.** Thử push thẳng vào `main` (`git push origin main` với một commit nhỏ). GitHub sẽ từ chối vì rule `pull_request` và `required_status_checks`.

## Chạy ở máy (không bắt buộc)

```bash
cd infra/terraform/github
terraform login                       # đăng nhập HCP Terraform một lần
export TF_CLOUD_ORGANIZATION=ic-thesis TF_WORKSPACE=interactive-curriculum-github
export GITHUB_TOKEN=<PAT ở bước 2>
terraform init && terraform plan      # không apply ở máy, để CI apply
```

Trên Windows PowerShell, đặt biến bằng `$env:GITHUB_TOKEN = "..."`.

Lần plan đầu, nếu workflow chưa từng chạy thì cần truyền id để import:

```bash
export TF_VAR_existing_main_ruleset_id=$(gh api repos/sondeptrys1tg/interactive-curriculum/rulesets --jq '.[] | select(.name=="main") | .id')
export TF_VAR_existing_pages_tag_policy_id=$(gh api repos/sondeptrys1tg/interactive-curriculum/environments/github-pages/deployment-branch-policies --jq '.branch_policies[] | select(.type=="tag") | .id')
```

Khi có VPS, phần Terraform cho máy chủ (Azure VM) và Ansible (cài Docker, chạy dịch vụ gửi thông báo, Grafana) sẽ nằm ở `infra/terraform/vps` và `infra/ansible`.
