---
name: rerun
description: Chạy lại riêng vài case của một phiên (hoặc mọi case chưa PASS), xóa kết quả và ảnh cũ trước khi chạy. Không chạy lại case đã PASS.
argument-hint: "[session id] [case ids, ví dụ 1,8,9]"
---

# /odoo-test:rerun

1. Xác định phiên và danh sách case. Người dùng không nêu case thì dùng mọi case chưa `PASS`.
2. `oqa session requeue --session S [--ids 1,8,9]`. Lệnh này đưa case về `QUEUED`, xóa kết quả và ảnh evidence cũ. Có `--ids` thì các case khác đang chờ được cất tạm sang `SKIPPED` (in trong `parked`).
3. Odoo của workspace phải đang chạy: `oqa ws check NAME`. Không chạy nếu lỗi kết nối.
4. Bật Monitor và khởi động các worker ở chế độ `session claim` theo bước 6–7 của `../odoo-test/SKILL.md`. Nếu Monitor vẫn chạy thì giữ nguyên. Với phiên còn `DONE` hoặc `STOPPED`, khởi động lại worker ngay sau khi phiên trở về `RUN`.
5. Chạy phiên (nền): `oqa session run --session S --workers N` và dùng cùng số worker chờ nhận việc. Nhiều case dùng chung user `admin` mà có case đổi ngôn ngữ thì dùng 1 worker. Theo dõi `agent_claimed`, advisor và reviewer trên Monitor.
6. Xong thì chạy `/odoo-test:status`. Muốn đưa các case đã cất tạm trở lại thì chạy `oqa session requeue --session S` không kèm `--ids`.
