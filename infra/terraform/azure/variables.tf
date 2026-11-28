variable "location" {
  description = "Vùng Azure. Tài khoản Azure for Students có thể bị giới hạn vùng: nếu báo lỗi chính sách, thử vùng khác."
  type        = string
  default     = "southeastasia"
}

variable "prefix" {
  description = "Tiền tố tên mọi resource."
  type        = string
  default     = "ic-delivery"
}

variable "vm_size" {
  description = "Cỡ máy. Standard_B1s (1 vCPU, 1 GiB) nằm trong nhóm miễn phí 12 tháng; Ansible thêm 2 GiB swap."
  type        = string
  default     = "Standard_B1s"
}

variable "admin_username" {
  description = "Tài khoản SSH trên máy (Ansible và workflow deploy dùng tài khoản này)."
  type        = string
  default     = "deploy"
}

variable "ssh_public_key" {
  description = "Khóa công khai SSH (một dòng ssh-ed25519 ...). Khóa bí mật tương ứng là secret VPS_SSH_KEY."
  type        = string

  validation {
    condition     = can(regex("^ssh-(ed25519|rsa) ", var.ssh_public_key))
    error_message = "ssh_public_key phải là một dòng bắt đầu bằng ssh-ed25519 hoặc ssh-rsa."
  }
}

variable "ssh_allowed_cidrs" {
  description = "Dải IP được SSH vào. Runner GitHub đổi IP liên tục nên mặc định mở cho mọi nơi; máy chỉ nhận khóa SSH."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "dns_label" {
  description = "Tên miền miễn phí <dns_label>.<vùng>.cloudapp.azure.com. Để trống: tự tạo từ prefix và id subscription."
  type        = string
  default     = ""
}

variable "os_disk_gb" {
  description = "Dung lượng ổ hệ điều hành (GB)."
  type        = number
  default     = 30
}
