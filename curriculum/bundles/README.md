# Gói dữ liệu từ các bên (JSON)

Mỗi file là **một phiên bản của một ngành**, đặt tên `<ngành>-<phiên bản>.json`, ví dụ `cs-2026.5.json`. Định dạng `curriculum-bundle/1` được mô tả trong `../schema/bundle.schema.json`. File mẫu `cs-2026.4.json` được xuất từ dữ liệu trong repo; muốn có mẫu của ngành khác thì chạy:

```bash
python tools/bundle.py export --program ce --out bundles/ce-2026.3.json
```

## Gửi file không cần Git

1. Vào thư mục `curriculum/bundles` trên GitHub, bấm **Add file → Upload files** và kéo file JSON vào.
2. Chọn **Create a new branch … and start a pull request**, rồi bấm **Propose changes** và **Create pull request**.
3. Workflow **Curriculum bundles** sẽ:
   - kiểm tra file (định dạng, tín chỉ, thứ tự môn tiên quyết);
   - build **PDF chương trình**;
   - so với phiên bản trước của cùng ngành và viết **báo cáo thay đổi**: lộ trình, môn bị kéo theo, tín chỉ từng kỳ, sinh viên bị ảnh hưởng, đề cương môn thay đổi.

   Phiên bản trước lấy theo thứ tự ưu tiên: file cũ hơn trong thư mục này, nếu không có thì bản đã phát hành gần nhất (tag).
4. Kết quả được comment lên PR. File PDF và báo cáo nằm trong mục **Artifacts** của lần chạy (tab Checks → Curriculum bundles → Summary).

## Chạy ở máy

```bash
python tools/bundle.py pdf bundles/cs-2026.5.json --out build/
python tools/bundle.py compare bundles/cs-2026.4.json bundles/cs-2026.5.json --out build/
python tools/bundle.py compare tag:cs-2026.4 bundles/cs-2026.5.json --out build/   # so với bản đã phát hành
```
