---
name: init
description: Chuẩn bị môi trường oqa lần đầu - kiểm tra Python, browser, workspace Odoo, build sitemap và đồng bộ BD (hashBD). Dùng khi mới cài plugin hoặc chạy lỗi môi trường.
argument-hint: "[workspace]"
---

# /odoo-test:init

Launcher: `bin/oqa` (Linux/macOS) hoặc `bin\oqa.cmd` (Windows) ở gốc plugin, tức `../../bin/oqa` tính từ file này. Giữ thư mục dự án của người dùng làm working directory.

1. Chạy `oqa doctor --fix`. Python lỗi thì hướng dẫn người dùng cài Python 3.10+, mở terminal mới rồi chạy lại. Không tự cài phần mềm hệ thống.
2. `oqa ws list`. Chưa có workspace thì hỏi URL, database, login rồi chạy `oqa ws add NAME --url URL --db DB --login LOGIN` (lệnh tự hỏi mật khẩu). Không tạo, copy hay xóa database.
3. `oqa ws check NAME`. Lỗi kết nối thì báo nguyên văn, không đoán.
4. Thiếu sitemap thì chạy `oqa sitemap build --ws NAME`.
5. Kiểm tra BD của workspace bằng `oqa ws bd status NAME`. Nếu có `library`, dùng kho BD đã đăng ký. Nếu không có `library` và `bd_count == 0`, hỏi người dùng có thư mục/file BD không (có thể bỏ qua); nếu có thì chạy `oqa ws bd add NAME "<path>"` rồi `oqa ws bd sync NAME`. Nếu có kho nguồn Excel và có file mới/đổi `hashBD` (`new_files`, `changed_files`, `stale_screens`), chạy `oqa ws bd sync NAME` để cập nhật các file `.md` bị cũ.
6. Báo kết quả: mỗi dòng của `doctor` là OK hay FAIL, workspace nào dùng được, trạng thái sitemap và BD (`fresh`/`stale`), bước tiếp theo là `/odoo-test:run`.
