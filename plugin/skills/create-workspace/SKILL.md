---
name: create-workspace
description: Tạo workspace Odoo (URL, database, login) để chạy test. Hai mode - ask (hỏi qua chat) và dashboard (form web cục bộ). Mật khẩu không đi qua chat.
argument-hint: "[tên workspace] [ask|dashboard]"
---

# /odoo-test:create-workspace

Workspace là một Odoo có sẵn của người dùng. Không tạo, copy hay xóa database. Thiếu gì thì hỏi.

Chưa biết mode thì hỏi người dùng chọn `ask` hay `dashboard`.

## Mode ask

1. Hỏi tên workspace, URL Odoo, tên database, login. Không hỏi mật khẩu trong chat.
2. Bảo người dùng tự chạy trong terminal (gõ `!` đầu dòng nếu đang trong Claude Code), lệnh tự hỏi mật khẩu:
   `oqa workspace create NAME --url URL --db DB --login LOGIN`
3. Lệnh kiểm tra đăng nhập trước khi ghi. Sai mật khẩu hoặc database thì không ghi gì, báo lại lỗi nguyên văn.

## Mode dashboard

1. Chạy `oqa workspace create --mode dashboard`. Lệnh bật dashboard (cổng 8787) nếu chưa chạy, mở trang tạo workspace trong trình duyệt rồi thoát ngay.
2. Bảo người dùng điền form trên trang (tên, URL, database, login, mật khẩu). Trang kiểm tra đăng nhập, lưu workspace, dựng sitemap, rồi tự chuyển sang trang workspace.
3. Form chỉ nghe ở 127.0.0.1, mật khẩu chỉ gửi tới máy này. Khi người dùng báo xong thì `oqa workspace list` để lấy tên.

## Sửa workspace

`oqa workspace update NAME [--url URL] [--db DB] [--login LOGIN] [--profile TÊN]`. Giá trị không truyền thì giữ nguyên. `--profile` tên mới thì thêm một tài khoản đăng nhập, người dùng tự gõ mật khẩu trong terminal. Đổi mật khẩu thì thêm `--password-stdin`. Trên dashboard: nút "Sửa" ở thẻ "Thông tin kết nối", và thẻ "Tài khoản" để thêm, sửa, xóa từng tài khoản. Lệnh đăng nhập thử trước, sai thì không đổi gì.

## Sau khi tạo

1. `oqa workspace check NAME`: đăng nhập từng môi trường và profile, in phiên bản Odoo.
2. `oqa workspace sitemap NAME`: dựng bản đồ menu và action mà profile thấy. Cần cho `analyze` và `start`.
3. Có thư mục source Odoo thì `oqa workspace source NAME PATH`: để `oqa survey` đọc ràng buộc Python phía server.
4. Có tài liệu Basic Design thì `oqa workspace bd add NAME PATH`, sau đó phân tích bằng `/odoo-test:bd NAME`. Trên dashboard có thể tải file hoặc nhập đường dẫn thư mục trong mục Basic Design.
5. Bước tiếp theo: `/odoo-test:analyze`.

Mật khẩu nằm trong `~/.odoo-test/secrets.json` (quyền 600), không bao giờ vào `workspace.json`, log hay recipe.
