terraform {
  required_version = ">= 1.10"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.15"
    }
  }

  # State trên HCP Terraform như infra/terraform/github, workspace riêng (TF_WORKSPACE,
  # mặc định interactive-curriculum-azure), Execution Mode = Local.
  cloud {}
}

# Đăng nhập Azure:
#   GitHub Actions: OIDC, không có mật khẩu nào được lưu (ARM_USE_OIDC=true, ARM_CLIENT_ID, ARM_TENANT_ID,
#                   ARM_SUBSCRIPTION_ID; xem README).
#   Ở máy:          `az login`, rồi đặt ARM_SUBSCRIPTION_ID.
provider "azurerm" {
  features {}
  # Chỉ đăng ký các resource provider cơ bản: tài khoản sinh viên đôi khi không được đăng ký hết.
  resource_provider_registrations = "core"
}
