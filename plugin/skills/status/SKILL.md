---
name: status
description: Xem tiến độ phiên oqa - số case PASS/FAIL/BLOCKED, bước thiếu ảnh, lỗi từng case. Chỉ đọc.
argument-hint: "[session id]"
---

# /odoo-test:status

Chỉ đọc. Không sửa DB.

1. Không có session id thì lấy phiên mới nhất: `oqa status --ws NAME` (hoặc hỏi người dùng nếu có nhiều workspace).
2. Chạy `oqa session summary --session S`.
3. Báo ngắn gọn, mỗi ý có số liệu: số case theo verdict và `phase`; các case `FAIL` hoặc `BLOCKED` kèm lỗi; các bước thiếu ảnh trước hoặc sau (`missing_evidence`).
4. Gợi ý bước tiếp: `/odoo-test:rerun` cho case lỗi, `/odoo-test:knowledge` nếu có bài học draft.
