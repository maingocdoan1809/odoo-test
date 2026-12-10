---
name: rerun
description: Chạy lại riêng vài case của một phiên (hoặc mọi case chưa PASS), xóa kết quả và ảnh cũ trước khi chạy. Không chạy lại case đã PASS.
argument-hint: "[session id] [case ids, ví dụ 1,8,9]"
---

# /odoo-test:rerun

1. Xác định phiên và danh sách case. Người dùng không nêu case thì dùng mọi case chưa `PASS`.
2. `oqa session requeue --session S [--ids 1,8,9]`. Lệnh này đưa case về `QUEUED`, xóa kết quả và ảnh evidence cũ. Có `--ids` thì các case khác đang chờ được cất tạm sang `SKIPPED` (in trong `parked`).
3. Odoo của workspace phải đang chạy: `oqa ws check NAME`. Không chạy nếu lỗi kết nối.
4. Chạy phiên (nền): `oqa session run --session S --workers N`. Nhiều case dùng chung user `admin` mà có case đổi ngôn ngữ thì dùng 1 worker.
5. Theo dõi như bước 6 của `../odoo-test/SKILL.md`: bật công cụ Monitor trên `oqa session watch --session S --stream --follow` (đã bật từ trước thì giữ nguyên), rồi xử lý từng dòng sự kiện (case agent, advisor, reviewer).
6. Xong thì chạy `/odoo-test:status`. Muốn đưa các case đã cất tạm trở lại thì chạy `oqa session requeue --session S` không kèm `--ids`.
