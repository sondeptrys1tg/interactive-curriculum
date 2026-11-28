output "public_ip" {
  description = "Địa chỉ IP tĩnh của máy."
  value       = azurerm_public_ip.ip.ip_address
}

output "fqdn" {
  description = "Tên miền của máy: đặt làm biến repo VPS_HOST; DELIVERY_URL = https://<fqdn>."
  value       = azurerm_public_ip.ip.fqdn
}

output "ssh" {
  description = "Lệnh SSH vào máy."
  value       = "ssh ${var.admin_username}@${azurerm_public_ip.ip.fqdn}"
}
