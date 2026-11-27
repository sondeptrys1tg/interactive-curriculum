# Đếm resource thật sự thay đổi trong `terraform show -json tfplan`.
# Bỏ qua data source (mode "data"): data source trong khối check luôn được đọc lại lúc apply.
[.resource_changes[]?
 | select(.mode == "managed")
 | select(.change.actions != ["no-op"] or .change.importing != null)]
| length
