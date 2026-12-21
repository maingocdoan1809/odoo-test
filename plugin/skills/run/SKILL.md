---
name: run
description: Chạy các recipe đã duyệt của một session trên Odoo thật, mở browser và màn hình lệnh trực tiếp, xử lý tạm dừng để sửa, báo kết quả và xuất report.xlsx.
argument-hint: "<session_id> [--case CASE] [--resume | --rerun | --stop]"
---

# /odoo-test:run

Đầu vào: id session (`oqa session show SESSION` để xem tình trạng). Recipe phải đã `oqa recipe approve`. Recipe đổi sau khi duyệt thì lệnh từ chối chạy.

## Chạy

`oqa run SESSION`. Mặc định mở cửa sổ Chromium phóng to vừa màn hình để người dùng xem, và mở một tab màn hình lệnh trực tiếp (từng lệnh với input, output, thời gian, ảnh). `--headless` tắt cửa sổ, `--no-live` tắt tab xem. Lệnh có thể chạy lâu, chạy ở nền nếu cần.

Trên dashboard (`/odoo-test:dashboard`) nút Chạy test làm đúng việc này, kèm ảnh trực tiếp và từng lệnh theo từng bước.

Mã thoát: 0 tất cả PASS, 10 có case FAIL, 11 có case BLOCKED hoặc bị dừng, 12 các case đã chạy đều PASS nhưng còn case `ready` chưa có recipe được duyệt (chưa test), 20 tạm dừng chờ sửa.

`oqa run` chỉ chạy các case đã duyệt và liệt kê case còn lại ở dòng `NOT TESTED`. Đây chưa phải kết thúc: báo cho người dùng còn bao nhiêu case chưa test và cần soạn tiếp recipe cho chúng (`/odoo-test:start`). Chỉ gọi là xong khi không còn case nào chưa có kết quả.

## Tạm dừng (mã 20)

Một lệnh không tìm thấy control (đã thử lại một lần) thì case dừng, browser vẫn mở. Lệnh in đường dẫn `repair/CASE.request.json`: lệnh bị vướng, lỗi, danh sách control đang hiện và ảnh.

1. Đọc request và ảnh. Tìm control đúng trong danh sách.
2. Ghi `repair/CASE.patch.json` dạng `{"args": {...}}` với **toàn bộ args mới** của lệnh đó. Chỉ được đổi tham số định vị: `name`, `label`, `text`, `field`, `section`, `control`, `option`, `row`, `notebook`, `path`, `action`, `model`.
3. Không được đổi giá trị, kết quả mong đợi hay thêm lệnh. Assertion không sửa được: đó là kết quả đã duyệt.
4. `oqa run SESSION --resume`. Patch sai bị từ chối kèm lý do ở `repair/CASE.rejected.json`. Tối đa 2 lần sửa mỗi lệnh, sau đó case BLOCKED.

## Kết quả

- PASS cần giá trị thực đọc từ màn hình khớp kết quả mong đợi. FAIL là nghiệp vụ sai, có giá trị thực và ảnh. BLOCKED là không kiểm tra được (thiếu cài đặt, lệnh ghi không rõ kết quả).
- Lệnh ghi không rõ kết quả (timeout, mất kết nối) thì case BLOCKED và không gửi lại. **Kiểm tra bản ghi trên Odoo trước khi chạy lại**, vì chạy lại có thể tạo bản ghi trùng.
- `oqa session show SESSION`: trạng thái từng case, step thiếu ảnh. `oqa report SESSION`: xuất `report.xlsx` (mỗi case một sheet, có ảnh). `oqa run` tự xuất khi xong.
- Chạy lại case không PASS: `oqa run SESSION --rerun` (hoặc `--case CASE --rerun`). Case đã PASS được giữ.
- Dừng giữa chừng: `oqa run SESSION --stop` (case dừng sau lệnh đang chạy).

## Báo cáo cho người dùng

Nêu từng case: trạng thái, và với FAIL thì step, giá trị mong đợi, giá trị thực, đường dẫn ảnh. Với BLOCKED nêu lý do và việc người dùng cần làm. Chỉ nói PASS khi `result.json` ghi PASS. Dữ liệu đã tạo trên Odoo có tiền tố `AUTO_TEST_`, nói rõ để người dùng biết cần dọn.
