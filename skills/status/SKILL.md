---
name: status
description: Xem tiến độ phiên oqa - số case PASS/FAIL/BLOCKED, số lần gọi AI, case cần chấm lại, lỗi lặp nhiều nhất. Chỉ đọc.
argument-hint: "[session id]"
---

# /odoo-test:status

Chỉ đọc. Không sửa DB, không gọi agent.

1. Không có session id thì lấy phiên mới nhất: `oqa status --ws NAME` (hoặc hỏi người dùng nếu có nhiều workspace).
2. Chạy `oqa session summary --session S`.
3. Báo ngắn gọn, mỗi ý có số liệu:
   - số case theo verdict và `phase` hiện tại;
   - `agent_calls`, `code_execs`, `fixes`;
   - các case trong `review_flags` (`uses_free`, `uses_debug_data`, `default_value_after_cron`...) cần `/odoo-test:review`;
   - `top_errors` lặp nhiều nhất;
   - từng case `FAIL` hoặc `BLOCKED` kèm lỗi.
4. Gợi ý bước tiếp: `/odoo-test:rerun` cho case lỗi, `/odoo-test:review` cho case `PASS` nhạy cảm, `/odoo-test:knowledge` nếu có bài học draft.
