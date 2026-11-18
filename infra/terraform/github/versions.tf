terraform {
  required_version = ">= 1.10"

  required_providers {
    github = {
      source  = "integrations/github"
      version = "~> 6.13"
    }
  }

  # State lưu trên HCP Terraform (gói Free). Tổ chức và workspace lấy từ biến môi trường
  # TF_CLOUD_ORGANIZATION và TF_WORKSPACE. Workspace phải đặt Execution Mode = Local:
  # plan/apply chạy trên GitHub Actions, HCP Terraform chỉ giữ state và khóa state.
  cloud {}
}

# Token lấy từ biến môi trường GITHUB_TOKEN (fine-grained PAT, xem README).
provider "github" {
  owner = var.owner
}
