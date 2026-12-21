---
name: start
description: Mở phiên test từ một analysis đã lưu - khảo sát màn hình Odoo, soạn recipe (danh sách lệnh UI) cho từng case, kiểm tra, người dùng duyệt. Chưa chạy gì trên Odoo ở bước ghi.
argument-hint: "<workspace> [--analysis ID]"
---

# /odoo-test:start

Đầu vào: workspace và id của một analysis đã lưu (hỏi nếu thiếu, thư mục `~/.odoo-test/workspaces/NAME/analyses/`). Đầu ra: một session có recipe đã duyệt.

Danh sách thao tác, định dạng recipe và các mẫu thao tác khó nằm ở [recipe-reference.md](recipe-reference.md). Đọc file đó trước khi soạn.

## 0. Phiên đã có, còn case thiếu recipe

Soạn recipe chỉ là bước chuẩn bị, không quyết định case có test được hay không: mọi case `ready` đều phải có recipe và được test. Không có case nào được bỏ qua vì "không soạn được". Thiếu thông tin chắc chắn thì vẫn viết bản tốt nhất theo hiểu biết của bạn, dựa trên analysis, Basic Design (nếu workspace có), sitemap và survey. Chỗ chưa chắc (tên nút, vị trí control) cứ viết theo suy đoán hợp lý, khi chạy hybrid sẽ tạm dừng và bạn sửa bằng patch. Nếu phiên đã mở mà còn case `ready` chưa có recipe (dashboard hoặc người dùng gửi `session`), không mở phiên mới: `oqa recipe check SESSION` nêu case nào chưa có recipe, soạn nốt cho các case đó rồi làm tiếp từ mục 4. Người dùng chạy các case đã duyệt trước được, còn phiên chỉ hoàn tất khi không còn case `ready` nào chưa có kết quả.

## 1. Mở phiên

`oqa start NAME --analysis ID` in `session` (ví dụ `s-20261221-142715-73e9`), thư mục `recipes/` và danh sách case `ready`. Case `needs_info` và `skip` không có recipe.

## 2. Khảo sát trước khi điền

Không đoán tên field, nút hay giá trị. Với mỗi action mà case đi qua:

- `oqa sitemap find TEXT --ws NAME` để tìm action XML ID.
- `oqa survey ACTION --ws NAME`: mọi loại view (form, list, search, kanban, calendar...), nút, tab, bộ lọc, field bắt buộc luôn luôn, field bắt buộc theo điều kiện kèm biểu thức, ràng buộc Python (cần source đã đăng ký). **Đọc đủ**, nhất là mục "required when" và "Python constraints". Không cắt đầu ra.
- `oqa form required ACTION --ws NAME --set field=value ...`: field nào bắt buộc ngay với các giá trị bạn định nhập. Giá trị date phải theo định dạng hiển thị của user (`12/28/2026`).
- Màn hình chưa rõ (danh sách con, hộp thoại, nút trùng tên): `oqa browser open --ws NAME`, rồi `oqa browser snapshot`, `oqa browser controls --field TÊN` (nút và cột của một danh sách con), `oqa browser do OP --args '{...}'` để thử từng lệnh. Browser mở cửa sổ phóng to và tab xem lệnh. `oqa browser state` cho biết đang có hộp thoại nào. Xong thì `oqa browser close`.
- Thử lệnh trên Odoo chỉ để khảo sát. Lệnh ghi (save, click nút, dialog) tạo dữ liệu thật: giá trị phải có tiền tố `AUTO_TEST_` (xem `test_prefix` trong workspace).

## 3. Soạn recipe

Mỗi case một file `recipes/CASE.json` trong thư mục session. Mỗi step có kết quả mong đợi phải có đúng một lệnh `expect.*` (hoặc `save` với `expect_error`) và một mục trong `expected`. Locator theo tên kỹ thuật, role, label, text. Không CSS, id, số action, sleep.

## 4. Kiểm tra và duyệt

1. `oqa recipe check SESSION`. Lỗi cú pháp, thao tác ngoài danh sách, thiếu `expect.*` thì phải sửa vì engine không chạy được. Phần mô phỏng form (field bắt buộc, lựa chọn, ngày) chỉ để cải thiện recipe, không phải cổng chặn: nếu mô phỏng không kết luận được thì chạy `--offline`, ghi cảnh báo và vẫn duyệt. Lệnh kiểm tra cú pháp và thao tác, rồi mô phỏng form bằng onchange của Odoo (2-3 giây mỗi form): báo field bắt buộc chưa điền tại mỗi `save` kèm điều kiện làm nó bắt buộc, lựa chọn không tồn tại, ngày sai định dạng. Sửa hết lỗi (`FAIL`), đọc cảnh báo (`warning`). `--offline` bỏ qua mô phỏng.
2. Mô phỏng không bắt được ràng buộc Python phía server. Đối chiếu với mục "Python constraints" của `survey`.
3. Tóm tắt: số case, số lệnh, số lệnh có thể ghi dữ liệu (`may write`), các cảnh báo.
4. Duyệt: `oqa recipe approve SESSION --case CASE` (lặp `--case`). Sau đó recipe đóng băng bằng digest, sửa thì phải duyệt lại.
   - **Yêu cầu đến từ dashboard** (`params.confirmed` là `true`): người dùng đã xác nhận testcase ở bước Duyệt và đó là sự đồng ý của họ. Hệ thống tự chuẩn bị tài nguyên, nên sau khi `recipe check` không còn lỗi thì bạn tự duyệt các case đã xác nhận, rồi báo số case, số lệnh, số lệnh ghi trong ghi chú.
   - **Chạy skill bằng tay** trong phiên chat: tóm tắt cho người dùng rồi hỏi họ trước khi duyệt.
5. Bước tiếp theo: `/odoo-test:run SESSION`.
