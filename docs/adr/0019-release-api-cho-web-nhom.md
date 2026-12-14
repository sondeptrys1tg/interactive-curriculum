# 0019. Release API cho web của nhóm: giao diện kéo thả thuộc web, phát hành thuộc DevOps

- Trạng thái: Chấp nhận; mục 2 (token chung) chỉ còn cho môi trường thử, chạy thật thay bởi [0020](0020-khoa-rieng-cho-tung-ben-tich-hop.md)
- Ngày: 2026-12-14
- Người viết code: Claude (theo lựa chọn "Release API + hợp đồng" của SON)

## Bối cảnh

SON (14/12): kéo thả là việc của web (Dev), còn việc của SON là CI/CD và tự động hóa. Cổng web (ADR 0014) đang tự
làm cả hai: màn kéo thả lẫn luồng xem trước, gửi duyệt, duyệt, phát hành. Khi ghép vào web interactive curriculum
của nhóm, hai bên sẽ làm trùng màn kéo thả, và ranh giới "ai chịu trách nhiệm phần nào" trong báo cáo bị mờ.

Web của nhóm chưa có, nên phần ghép phải thử được trước khi có web thật.

## Quyết định

1. **Ranh giới.** Web lo giao diện (kéo thả, sửa đề cương) và đăng nhập người dùng. DevOps lo mọi thứ sau khi người
   dùng bấm: luật kiểm tra, đánh giá tác động, mở PR, CI, duyệt bốn mắt, merge, tag, publish, phân phối, theo dõi.
   Điểm ghép là **Release API** `/v1` trong cổng web, hợp đồng ở `contracts/release-api.yaml`:
   `GET /v1/programs`, `GET /v1/programs/{program}` (bảng các kỳ để vẽ), `POST /v1/changes/preview`,
   `POST /v1/requests` (gửi duyệt), `GET /v1/requests[/{id}]` (trạng thái, CI, lịch sử),
   `POST /v1/requests/{id}/approve`, `POST /v1/requests/{id}/reject`.
2. **Xác thực máy với máy.** Máy chủ web gửi `Authorization: Bearer <RELEASE_API_TOKEN>` và `X-User-Email` của người
   đang thao tác. Quyền vẫn tính theo vai trò của email đó ở từng khoa trong cổng (soạn / duyệt), nên luật bốn mắt
   không phụ thuộc web. Không đặt token thì `/v1` tắt (503). Token không bao giờ xuống trình duyệt.
3. **Một nguồn dữ liệu.** API dùng chung bảng `requests`, cùng `curriculum/tools`, cùng repo với cổng. Yêu cầu gửi qua
   API hiện trên trang duyệt của cổng, nên người duyệt dùng được ngay cả khi web chưa có màn duyệt.
4. **Trang kéo thả của cổng giữ lại nhưng gắn nhãn "giao diện mẫu"**: để demo và để thử luồng khi web chưa xong.
5. **Không lộ danh tính sinh viên.** Xem trước chỉ trả số người bị ảnh hưởng, không trả mã sinh viên.
6. **Chống gửi trùng.** Gửi lại đúng bộ thay đổi đang chờ duyệt trả về yêu cầu cũ (200), không mở PR thứ hai.
7. **Hợp đồng viết tay là nguồn sự thật**, phục vụ ở `/v1/docs`. Test giữ hai bên khớp nhau (bên dưới).

## Thử khi chưa ghép với web

| Lớp | Ở đâu | Bắt được gì |
|---|---|---|
| Unit | `services/portal/tests/test_portal.py`, `curriculum/tests` | luật, tác động, áp thao tác |
| API đóng vai web | `services/portal/tests/test_release_api.py` | trọn luồng xem trước → gửi → duyệt → tag; quyền, bốn mắt, gửi trùng, lỗi kho |
| Hợp đồng | `services/portal/tests/test_release_contract.py` | đường dẫn khớp hợp đồng; mọi response khớp schema; Schemathesis bắn dữ liệu ngẫu nhiên, cấm lỗi 500 |
| Mock cho Dev | `npx @stoplight/prism-cli mock contracts/release-api.yaml` | Dev làm giao diện khi cổng chưa chạy |
| Pipeline | `services/delivery/tests/*e2e.py`, `curriculum` publish-e2e | phần sau merge: tag, publish, gửi tin |

Lần chạy đầu, Schemathesis tìm ra một lỗi thật: số yêu cầu lớn hơn kiểu số nguyên của CSDL làm API trả 500. Đã chặn
ở cửa (1 ≤ id ≤ 2³¹−1) và ghi vào hợp đồng.

## Phương án đã cân nhắc

- **Để web tự gọi GitHub (mở PR, merge).** Loại: web phải giữ token ghi repo, tự làm lại luật, tác động, bốn mắt;
  DevOps mất chỗ đứng để đảm bảo "không có gì lên website mà chưa qua CI và người duyệt".
- **Web nhúng màn kéo thả của cổng bằng iframe.** Loại: cookie bên thứ ba bị chặn nên đăng nhập không giữ được
  (ADR 0018); giao diện cũng không theo phong cách web nhóm.
- **OAuth/OIDC giữa web và cổng ngay bây giờ.** Hoãn: đúng hơn về lâu dài (mỗi người một token), nhưng cần nhà cung
  cấp danh tính chung của trường. Token chung + email là đủ cho khung, vì chỉ máy chủ web giữ token.
- **Sinh hợp đồng từ code (FastAPI OpenAPI).** Loại: hợp đồng là cam kết giữa hai người; viết tay rồi test so khớp
  thì sửa code không vô tình làm đổi cam kết.

## Hệ quả

- Báo cáo ghi rõ: giao diện thuộc web nhóm; Release API, CI/CD, duyệt, phát hành, phân phối, giám sát thuộc DevOps.
- Đổi API phải sửa `contracts/release-api.yaml` trong cùng PR, không thì test hợp đồng đỏ.
- Web phải đăng nhập người dùng trước khi gọi; cổng tin `X-User-Email` từ máy chủ có token. Lộ token = ai cũng mạo
  danh được, nên token để trong biến môi trường của máy chủ web, đổi định kỳ. Nâng cấp sau: OIDC/SSO, token theo
  từng web, giới hạn tần suất gọi.
- Chưa có: tạo bản nháp nhiều bước trên cổng qua API (web giữ bản nháp của nó và gửi một lần), thêm/bớt môn.
