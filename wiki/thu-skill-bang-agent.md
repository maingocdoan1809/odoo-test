---
slug: thu-skill-bang-agent
scope: skills
updated: 2026-12-24
---

# Sửa skill xong thì cho một agent mới làm thử, rồi chạy thật recipe nó viết

Doan chốt ngày 2026-12-24, sub-agent dùng Sonnet, phải được Doan cho phép trước.

- Cho agent một `ODOO_TEST_HOME` riêng, không có bài làm cũ, và cấm đọc `~/.odoo-test`. Chọn ít case nhưng khác loại (layout, biên, nhiều bản ghi, lọc, drill-down).
- Hỏi nó chỗ nào phải đoán hoặc phải đọc code của tool. Tự kiểm lại từng điểm trước khi sửa.
- Quy tắc nào code chặn được thì đưa vào `submit`, phần còn lại mới viết vào skill.

**Why:** Lần thử đầu tìm ra lỗi mà test tự động và người viết đều không thấy: ngày giờ trong `domain` của `data` bị hiểu là UTC, lệch 9 giờ với tài khoản Nhật.

**How to apply:** Sau mỗi lần sửa lớn `skills/analyze`, `skills/start`. Mọi ngày giờ trong `data` giờ theo timezone tài khoản chạy. Riêng `expect.rpc` vẫn là UTC, vì recipe cũ đã viết vậy.
