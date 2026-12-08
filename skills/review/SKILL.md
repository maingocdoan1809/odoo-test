---
name: review
description: Chấm lại độc lập các case PASS nhạy cảm (dùng o.free, đọc raw data, giá trị mặc định sau cron) bằng agent oqa-reviewer; từ chối PASS giả.
argument-hint: "[session id] [case ids]"
---

# /odoo-test:review

1. `oqa session summary --session S`. Lấy các case `PASS` có trong `review_flags`, hoặc đúng các case người dùng nêu.
2. Mỗi case gọi sub-agent `oqa-reviewer` với `LAUNCHER`, `SID`, `CID`. Các case độc lập thì gọi song song.
3. Reviewer trả `APPROVE: ...` hoặc `REJECT: ...`.
4. `REJECT` thì chạy `oqa session reject-pass --session S --case C --reason "<lý do>"` (đưa case về hàng đợi kèm gợi ý), rồi hỏi người dùng có chạy lại ngay không (`/odoo-test:rerun`).
5. Báo bảng ngắn: case, kết luận, căn cứ một câu. Không tự đổi kết luận của reviewer.
