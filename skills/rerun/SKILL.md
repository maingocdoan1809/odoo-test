---
name: rerun
description: Chạy lại riêng vài case của một phiên (hoặc mọi case chưa PASS), xóa kết quả và ảnh cũ trước khi chạy. Không chạy lại case đã PASS.
argument-hint: "[session id] [case ids, ví dụ 1,8,9]"
---

# /odoo-test:rerun

1. Xác định phiên và danh sách case. Người dùng không nêu case thì dùng mọi case chưa `PASS`.
2. Odoo của workspace phải đang chạy: `oqa ws check NAME`. Không chạy nếu lỗi kết nối.
3. Sửa script của case lỗi nếu cần (`oqa script FILE --ws NAME` để thử một case).
4. `oqa batch --session S --scripts DIR --cases 1,8,9`. Lệnh bỏ qua case đã PASS và ghi attempt mới, ảnh và kết quả cũ không bị trộn.
5. Xong thì chạy `/odoo-test:status`.
