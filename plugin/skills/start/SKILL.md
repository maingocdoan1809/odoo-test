---
name: start
description: Mở phiên test từ một analysis đã lưu - khảo sát màn hình Odoo, soạn recipe (danh sách lệnh UI) cho từng case, kiểm tra, người dùng duyệt. Chưa chạy gì trên Odoo ở bước ghi.
argument-hint: "<workspace> [--analysis ID]"
---

# /odoo-test:start

Đầu vào: workspace và id của một analysis đã lưu (hỏi nếu thiếu, thư mục `~/.odoo-test/workspaces/NAME/analyses/`). Phiên có thể gồm case có script đầy đủ, case có script một phần và case do AI điều khiển từ đầu.

Danh sách thao tác, định dạng recipe và các mẫu thao tác khó nằm ở [recipe-reference.md](recipe-reference.md). Đọc file đó trước khi soạn. Case cần khóa `data` thì đọc thêm [data-reference.md](data-reference.md).

## 0. Phạm vi chuẩn bị

Nếu có `params.session`, dùng phiên đó. Chỉ chuẩn bị các case trong `params.cases` khi có danh sách. Đọc `analysis.json` của phiên, đối chiếu với `oqa recipe check SESSION --offline`. Tôn trọng danh sách đã xác nhận, giữ nguyên recipe đã duyệt và case đang chạy. Case thiếu script vẫn chạy được bằng AI.

## 1. Mở phiên

`oqa start NAME --analysis ID` in `session` (ví dụ `s-20261221-142715-73e9`), thư mục `recipes/` và danh sách case `ready`. Với màn hình đầu đã xác định qua sitemap, phiên có sẵn lệnh mở màn hình. Bổ sung các lệnh còn thiếu vào bản nháp này. Case `needs_info` và `skip` không có recipe.

## 2. Khảo sát trước khi điền

Đọc `bd_refs`, `bd_note` và các xác nhận của người dùng trong analysis của phiên. Dùng `oqa bd show PAGE --ws NAME` khi cần chi tiết. Nếu SHA-256 đã đổi, báo khác biệt và giữ nguyên kỳ vọng của phiên. Không thay expected đã xác nhận bằng nội dung của BD mới.

Không đoán tên field, nút hay giá trị. Với mỗi action mà case đi qua:

- `oqa sitemap find TEXT --ws NAME` để tìm action XML ID.
- `oqa survey ACTION --ws NAME`: mọi loại view (form, list, search, kanban, calendar...), nút, tab, filter và group by có sẵn (nhãn theo từng ngôn ngữ, domain), field bắt buộc luôn luôn, field bắt buộc theo điều kiện kèm biểu thức, ràng buộc Python (cần source đã đăng ký). **Đọc đủ**, nhất là mục "required when" và "Python constraints". Không cắt đầu ra.
- `oqa form required ACTION --ws NAME --set field=value ...`: field nào bắt buộc ngay với các giá trị bạn định nhập. Giá trị date phải theo định dạng hiển thị của user (`12/28/2026`).
- Màn hình chưa rõ (danh sách con, hộp thoại, nút trùng tên): `oqa browser open --ws NAME`, rồi `oqa browser snapshot`, `oqa browser controls --field TÊN` (nút và cột của một danh sách con), `oqa browser do OP --args '{...}'` để thử từng lệnh. Browser mở cửa sổ phóng to và tab xem lệnh. `oqa browser state` cho biết đang có hộp thoại nào. Xong thì `oqa browser close`.
- Thử lệnh trên Odoo chỉ để khảo sát. Lệnh ghi (save, click nút, dialog) tạo dữ liệu thật: giá trị phải có tiền tố `AUTO_TEST_` (xem `test_prefix` trong workspace).

## 3. Soạn recipe

Chuẩn bị theo hai lượt để case khó không làm những case sau mất script.

1. Lưu ngay phần chắc chắn cho từng case vào `recipes/CASE.json` với `"handoff": true`. Mở đúng màn hình, tìm bản ghi hoặc mở form mới theo testcase, nhập từng field đã xác định bằng `set` hoặc `line.add`. Dừng trước thao tác chưa chắc, không đoán dữ liệu, nút ghi hoặc kết quả mong đợi. Nếu chưa xác định được cả màn hình, ghi lý do trong ghi chú của case và để AI điều khiển từ đầu.
2. Hoàn thiện từng script. Phải kiểm tra kỳ vọng của bước trước khi chuyển sang bước sau. Nếu đã bao phủ toàn bộ case, bỏ `handoff`. Bước còn lại thì đổi `true` thành lý do từng bước `{"4": "..."}`. Nếu còn thiếu, giữ phần chạy được và `handoff` để AI làm tiếp trên cùng màn hình. Đừng thêm assertion cho đủ số lượng. Mỗi assertion phải kiểm tra đúng nội dung, giá trị và điều kiện của expected gốc. Xem ví dụ trong [recipe-reference.md](recipe-reference.md).

## 4. Kiểm tra và duyệt

1. Chạy riêng `oqa recipe check SESSION --case CASE` cho từng case. Sửa lỗi cú pháp, thao tác ngoài danh sách và các bước script đã hoàn thành mà còn thiếu lệnh kiểm tra. Phần mô phỏng form (field bắt buộc, lựa chọn, ngày) chỉ để cải thiện recipe, không phải cổng chặn: nếu mô phỏng không kết luận được thì chạy `--offline`, ghi cảnh báo và vẫn duyệt. Lệnh kiểm tra cú pháp và thao tác, rồi mô phỏng form bằng onchange của Odoo (2-3 giây mỗi form): báo field bắt buộc chưa điền tại mỗi `save` kèm điều kiện làm nó bắt buộc, lựa chọn không tồn tại, ngày sai định dạng. Sửa hết lỗi (`FAIL`), đọc cảnh báo (`warning`). `--offline` bỏ qua mô phỏng.
2. Mô phỏng không bắt được ràng buộc Python phía server. Đối chiếu với mục "Python constraints" của `survey`.
3. Báo số case có script đầy đủ, script một phần, AI điều khiển từ đầu, lý do từng case còn thiếu và số lệnh có thể ghi dữ liệu.
4. Duyệt: `oqa recipe approve SESSION --case CASE` cho từng case hợp lệ. Nếu một case lỗi, giữ lại phần hợp lệ với `handoff` hoặc giao AI từ đầu, tiếp tục xử lý case khác. Sau đó recipe đóng băng bằng digest, sửa thì phải duyệt lại.
   - **Yêu cầu đến từ dashboard** (`params.confirmed` là `true`): người dùng đã xác nhận testcase ở bước Duyệt và đó là sự đồng ý của họ. Hệ thống tự chuẩn bị tài nguyên, nên tự duyệt từng script hợp lệ trong danh sách đã xác nhận, kể cả script một phần, rồi báo số case, số lệnh, số lệnh ghi trong ghi chú.
   - **Chạy skill bằng tay** trong phiên chat: tóm tắt cho người dùng rồi hỏi họ trước khi duyệt.
5. Bước tiếp theo: `/odoo-test:run SESSION`.
