# Gói dữ liệu từ các bên (Excel hoặc JSON)

Mỗi file là **một phiên bản của một ngành**, đặt tên `<ngành>-<phiên bản>.xlsx` hoặc `<ngành>-<phiên bản>.json`, ví dụ `cs-2026.5.xlsx`.

- **Excel** dành cho người không viết code. CI tự chuyển file Excel sang JSON (`tools/excel.py`), nên không cần đụng tới JSON.
- **JSON** (định dạng `curriculum-bundle/1`, mô tả trong `../schema/bundle.schema.json`) dành cho hệ thống khác xuất dữ liệu tự động. File mẫu `cs-2026.4.json` được xuất từ dữ liệu trong repo.

## Cách làm giống IaC

| IaC (Terraform) | Ở đây |
| --- | --- |
| File khai báo `.tf` | File Excel của một ngành: khai báo chương trình muốn có, không ghi các bước làm |
| `terraform validate` | CI kiểm tra file: ô sai báo theo sheet và dòng, rồi kiểm tra tín chỉ và thứ tự môn tiên quyết |
| `terraform plan` | Comment trên PR: PDF chương trình và báo cáo thay đổi so với phiên bản trước (môn bị kéo theo, sinh viên bị ảnh hưởng, mức rủi ro) |
| `terraform apply` | Merge PR: phiên bản đã duyệt được lưu trên main, CI build lại PDF. Bước này **chưa** ghi vào `data/` nên chưa tự publish (Pages, email); muốn publish thì dùng form phát hành hoặc sửa `data/` như cũ |

## Lấy file Excel để sửa

- Tải bản hiện tại trên trang chương trình (GitHub Pages): link **File Excel để sửa**, tức `xlsx/<ngành>.xlsx`.
- Hoặc chạy ở máy: `python tools/excel.py export --program cs --out cs-2026.5.xlsx`.

File có các sheet sau:

| Sheet | Nội dung |
| --- | --- |
| Hướng dẫn | Cách điền |
| Chương trình | Mã ngành, tên, **phiên bản**, luật tín chỉ |
| Kỳ học | Danh sách kỳ, kỳ hè, kỳ được miễn tín chỉ tối thiểu |
| Lộ trình | Mỗi dòng là một môn hoặc một ô tự chọn trong một kỳ |
| Tự chọn | Các nhóm môn tự chọn |
| Môn học | Mã, tên, tín chỉ (lý thuyết, thực hành), môn song hành |
| Quan hệ | Môn trước, môn sau, loại (Tiên quyết, Học trước, Song hành) |
| Đề cương | Mô tả, mục tiêu, CLO, nội dung, đánh giá, tài liệu của từng môn |

Các cột mã môn, loại quan hệ, Có/Không có danh sách chọn sẵn. Ô nhiều mục (CLO, nội dung, tài liệu) ghi mỗi mục một dòng (Alt+Enter).

Sau khi sửa, **đổi phiên bản** trong sheet Chương trình và **đặt tên file** theo phiên bản mới, ví dụ `cs-2026.5.xlsx`.

## Gửi file không cần Git

1. Vào thư mục `curriculum/bundles` trên GitHub, bấm **Add file → Upload files** và kéo file Excel (hoặc JSON) vào.
2. Chọn **Create a new branch … and start a pull request**, rồi bấm **Propose changes** và **Create pull request**.
3. Workflow **Curriculum bundles** sẽ:
   - chuyển Excel sang JSON. Ô nào sai thì comment lỗi theo sheet và dòng, ví dụ `Sheet 'Lộ trình', dòng 3: Mã môn 'IT13IU' không có trong sheet Môn học.`;
   - kiểm tra dữ liệu (tín chỉ, thứ tự môn tiên quyết);
   - build **PDF chương trình**;
   - so với phiên bản trước của cùng ngành và viết **báo cáo thay đổi**: lộ trình, môn bị kéo theo, tín chỉ từng kỳ, sinh viên bị ảnh hưởng, đề cương môn thay đổi.

   Phiên bản trước lấy theo thứ tự ưu tiên: file có phiên bản ngay dưới trong thư mục này, nếu không có thì tag đã phát hành ngay trước.
4. Kết quả được comment lên PR. File PDF, báo cáo và JSON chuyển từ Excel nằm trong mục **Artifacts** của lần chạy (tab Checks → Curriculum bundles → Summary).
5. Có lỗi thì sửa file Excel và upload lại vào **cùng nhánh** của PR. CI chạy lại và cập nhật comment.

## Chạy ở máy

```bash
python tools/excel.py export --program cs --out bundles/cs-2026.5.xlsx       # file Excel từ dữ liệu hiện tại
python tools/excel.py to-json bundles/cs-2026.5.xlsx --out build/cs-2026.5.json   # lỗi thì mã thoát 2
python tools/bundle.py pdf build/cs-2026.5.json --out build/
python tools/bundle.py compare tag:cs-2026.4 build/cs-2026.5.json --out build/  # so với bản đã phát hành
python tools/bundle.py export --program ce --out bundles/ce-2026.3.json        # gói JSON của ngành khác
```
