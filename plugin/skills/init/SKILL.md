---
name: init
description: Chuẩn bị môi trường oqa lần đầu - tạo thư mục ~/.odoo-test, python env, Chromium, thêm lệnh oqa vào PATH. Chạy lại an toàn, có rồi thì chỉ báo.
---

# /odoo-test:init

Lệnh `oqa` chưa có trên PATH trước khi init. Lần đầu gọi `bin/oqa` (Linux, macOS, WSL) hoặc `bin\oqa.cmd` (Windows) ở gốc plugin, tức `../../bin/oqa` tính từ file này. Sau init thì dùng `oqa`.

1. Chạy `oqa init`. Mỗi dòng in ra là OK hoặc FAIL. Đọc hết, không chỉ dòng cuối.
2. Python lỗi hoặc thấp hơn 3.10: dừng, bảo người dùng cài Python 3.10+, mở terminal mới rồi chạy lại. Không tự cài phần mềm hệ thống.
3. Chromium tải lỗi (proxy, offline): báo nguyên văn, gợi ý đặt `HTTPS_PROXY` rồi `oqa init --fix`.
4. Dòng `path` có "added": nói với người dùng mở terminal mới thì `oqa` mới có trên PATH.
5. `oqa init --fix` dựng lại python env hỏng. Chỉ dùng khi dòng `venv` báo FAIL.
6. Xong thì chạy `oqa workspace list`. Chưa có workspace nào thì bước tiếp theo là `/odoo-test:create-workspace`.

Dữ liệu nằm trong `~/.odoo-test` (đổi bằng biến `ODOO_TEST_HOME`). Không ghi gì vào thư mục dự án của người dùng.
