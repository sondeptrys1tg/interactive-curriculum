output "pages_url" {
  description = "Địa chỉ GitHub Pages."
  value       = github_repository_pages.site.html_url
}

output "main_ruleset_id" {
  description = "Id ruleset bảo vệ main."
  value       = github_repository_ruleset.main.ruleset_id
}
