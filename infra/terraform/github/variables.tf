variable "owner" {
  description = "Chủ repo trên GitHub."
  type        = string
  default     = "sondeptrys1tg"
}

variable "repository" {
  description = "Tên repo được quản lý."
  type        = string
  default     = "interactive-curriculum"
}

variable "required_checks" {
  description = "Các check bắt buộc xanh trước khi merge vào main."
  type        = list(string)
  default     = ["ci-ok"]
}

variable "required_approvals" {
  description = "Số người duyệt bắt buộc. Để 0 khi chỉ có một người làm (GitHub không cho tự duyệt PR của mình)."
  type        = number
  default     = 0
}

variable "pages_tag_pattern" {
  description = "Chỉ tag khớp mẫu này mới được deploy GitHub Pages, ví dụ cs-2026.5."
  type        = string
  default     = "*-*.*"
}

variable "pages_rollback_branch" {
  description = "Nhánh được deploy GitHub Pages để rollback về bản phát hành cũ (workflow curriculum-rollback.yml)."
  type        = string
  default     = "main"
}

variable "workflow_token_permissions" {
  description = "Quyền mặc định của GITHUB_TOKEN: read hoặc write."
  type        = string
  default     = "write"

  validation {
    condition     = contains(["read", "write"], var.workflow_token_permissions)
    error_message = "Chỉ nhận read hoặc write."
  }
}

variable "required_secrets" {
  description = "Secret mà workflow publish cần. Terraform chỉ kiểm tra tên có tồn tại, không đọc hay lưu giá trị."
  type        = list(string)
  default = [
    "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "TEAMS_WEBHOOK_URL",
    "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "MAIL_FROM",
  ]
}

# Id của các thứ đã tạo bằng tay trên web, để Terraform nhận quản lý (import) thay vì tạo trùng.
# Workflow terraform-github.yml tự tìm hai id này bằng API rồi truyền vào; chạy ở máy thì
# xem README mục "Chạy ở máy".
variable "existing_main_ruleset_id" {
  description = "Id ruleset bảo vệ main đã tạo bằng tay (null nếu chưa có hoặc đã import)."
  type        = number
  default     = null
}

variable "existing_pages_tag_policy_id" {
  description = "Id luật tag của environment github-pages đã tạo bằng tay (null nếu chưa có hoặc đã import)."
  type        = number
  default     = null
}
