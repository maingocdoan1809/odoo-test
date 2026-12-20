---
name: dashboard
description: Mở dashboard oqa bằng browser - xem phân tích, duyệt và xác nhận, theo dõi case đang chạy, ảnh evidence.
argument-hint: "[session id] [workspace]"
---

# /odoo-test:dashboard

1. Xác định workspace và phiên. Người dùng nêu session id thì dùng nó. Không nêu thì lấy phiên mới nhất của workspace bằng `oqa status --ws NAME`.
2. Chạy nền (lệnh không tự thoát): `oqa dashboard --session S` hoặc `oqa dashboard --ws NAME`. Lệnh tự mở browser (browser Windows khi chạy trong WSL), tự chọn cổng trống nếu 8888 đã bị dùng, và in `Dashboard: <url>`.
3. Đã có dashboard chạy từ trước thì không mở thêm: báo lại link cũ.
4. Đưa link in ra cho người dùng, không tự bịa cổng. Trình duyệt không mở được thì thêm `--no-browser` và chỉ đưa link.
5. Phiên ở trạng thái `REVIEW` thì nhắc: chỉ người dùng bấm xác nhận trên dashboard.
