# Nhận quản lý các cài đặt đã làm bằng tay trên web. Sau lần apply đầu tiên, các khối này
# không làm gì nữa (tài nguyên đã nằm trong state) nên có thể để nguyên.

import {
  for_each = var.existing_main_ruleset_id == null ? {} : { main = var.existing_main_ruleset_id }
  to       = github_repository_ruleset.main
  id       = "${var.repository}:${each.value}"
}

import {
  for_each = var.existing_pages_tag_policy_id == null ? {} : { tags = var.existing_pages_tag_policy_id }
  to       = github_repository_environment_deployment_policy.pages_tags
  id       = "${var.repository}:github-pages:${each.value}"
}

import {
  to = github_repository_pages.site
  id = var.repository
}

import {
  to = github_repository_environment.pages
  id = "${var.repository}:github-pages"
}

import {
  to = github_workflow_repository_permissions.this
  id = var.repository
}

import {
  to = github_repository_vulnerability_alerts.this
  id = var.repository
}

import {
  to = github_repository_dependabot_security_updates.this
  id = var.repository
}
