# Cấu hình repo GitHub dưới dạng code. Chỉ quản lý các phần cài đặt quan trọng cho pipeline,
# không quản lý bản thân repo (github_repository) để không có đường nào lỡ tay xóa repo.

locals {
  repo = var.repository
}

# ------------------------------------------------------------------ bảo vệ nhánh main

resource "github_repository_ruleset" "main" {
  repository  = local.repo
  name        = "main"
  target      = "branch"
  enforcement = "active"

  conditions {
    ref_name {
      include = ["~DEFAULT_BRANCH"]
      exclude = []
    }
  }

  rules {
    deletion         = true # không xóa được main
    non_fast_forward = true # không force-push vào main

    pull_request {
      required_approving_review_count = var.required_approvals
      allowed_merge_methods           = ["merge", "squash", "rebase"]
    }

    required_status_checks {
      dynamic "required_check" {
        for_each = var.required_checks
        content {
          context        = required_check.value
          integration_id = 15368 # GitHub Actions: chỉ nhận check do Actions báo, không nhận status giả từ API
        }
      }
    }
  }
}

# ------------------------------------------------------------------ GitHub Pages và environment

resource "github_repository_pages" "site" {
  repository = local.repo
  build_type = "workflow" # deploy bằng workflow curriculum-publish.yml
}

resource "github_repository_environment" "pages" {
  repository  = local.repo
  environment = "github-pages"

  deployment_branch_policy {
    protected_branches     = false
    custom_branch_policies = true
  }
}

resource "github_repository_environment_deployment_policy" "pages_tags" {
  repository  = local.repo
  environment = github_repository_environment.pages.environment
  tag_pattern = var.pages_tag_pattern
}

# Rollback (curriculum-rollback.yml) chạy trên main, không phải trên tag, nên main cũng được deploy.
# Nó chỉ deploy lại file đã build của một bản cũ có manifest được ký, không build từ main.
resource "github_repository_environment_deployment_policy" "pages_rollback" {
  repository     = local.repo
  environment    = github_repository_environment.pages.environment
  branch_pattern = var.pages_rollback_branch
}

# ------------------------------------------------------------------ GitHub Actions

resource "github_workflow_repository_permissions" "this" {
  repository                       = local.repo
  default_workflow_permissions     = var.workflow_token_permissions
  can_approve_pull_request_reviews = true # bot curriculum-requests tạo PR yeu-cau/<số issue>
}

# ------------------------------------------------------------------ bảo mật phụ thuộc

resource "github_repository_vulnerability_alerts" "this" {
  repository = local.repo
  enabled    = true
}

resource "github_repository_dependabot_security_updates" "this" {
  repository = local.repo
  enabled    = true

  depends_on = [github_repository_vulnerability_alerts.this]
}

# ------------------------------------------------------------------ nhãn dùng trong issue form

resource "github_issue_label" "curriculum_request" {
  repository  = local.repo
  name        = "yeu-cau-curriculum"
  color       = "1d76db"
  description = "Yêu cầu sửa chương trình đào tạo gửi qua issue form"
}

# ------------------------------------------------------------------ kiểm tra secret (chỉ tên)

# Data source đặt trong khối check: thiếu quyền đọc secret thì chỉ cảnh báo, không làm hỏng plan.
check "publish_secrets" {
  data "github_actions_secrets" "repo" {
    name = local.repo
  }

  assert {
    condition = length(setsubtract(var.required_secrets, [for s in data.github_actions_secrets.repo.secrets : s.name])) == 0
    error_message = format("Thiếu secret cho workflow publish: %s",
    join(", ", setsubtract(var.required_secrets, [for s in data.github_actions_secrets.repo.secrets : s.name])))
  }
}
