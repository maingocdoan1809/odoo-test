---
name: init
description: Chuẩn bị môi trường oqa lần đầu - kiểm tra Python, browser, workspace Odoo, build sitemap. Dùng khi mới cài plugin hoặc chạy lỗi môi trường.
argument-hint: "[workspace]"
---

# /odoo-test:init

Launcher: `bin/oqa` (Linux/macOS) hoặc `bin\oqa.cmd` (Windows) ở gốc plugin, tức `../../bin/oqa` tính từ file này. Giữ thư mục dự án của người dùng làm working directory.

1. Chạy `oqa doctor --fix`. Python lỗi thì hướng dẫn người dùng cài Python 3.10+, mở terminal mới rồi chạy lại. Không tự cài phần mềm hệ thống.
2. `oqa ws list`. Chưa có workspace thì hỏi URL, database, login rồi chạy `oqa ws add NAME --url URL --db DB --login LOGIN` (lệnh tự hỏi mật khẩu). Không tạo, copy hay xóa database.
3. `oqa ws check NAME`. Lỗi kết nối thì báo nguyên văn, không đoán.
4. Thiếu sitemap thì chạy `oqa sitemap build --ws NAME`.
5. Báo kết quả: mỗi dòng của `doctor` là OK hay FAIL, workspace nào dùng được, bước tiếp theo là `/odoo-test:run`.
