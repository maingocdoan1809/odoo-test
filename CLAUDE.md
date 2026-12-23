@AGENTS.md

## Riêng cho Claude Code

- Chỉ đọc `PLAN.md` khi sửa code của tool. Chạy testcase bằng skill thì không cần.

## Ghi quyết định vào wiki

- Khi chốt một quyết định về tool (cách làm được chọn, hướng bị bỏ, quy ước mới, gotcha tốn công tìm ra), ghi vào `wiki/` bằng skill `project-wiki` ngay trong phiên đó, không cần đợi Doan nhắc. Ghi xong báo một câu kèm tên entry.
- Mỗi entry nêu quyết định, lý do (**Why:**) và khi nào áp dụng (**How to apply:**). Quyết định đổi thì sửa entry cũ, không tạo entry trùng.
- Trước khi đổi hành vi của `oqa`, đọc `wiki/index.md` và chỉ mở entry liên quan. Nếu định làm khác một quyết định đã ghi thì hỏi Doan trước.
- Không ghi thứ đọc code hoặc `git log` là thấy, tiến độ công việc, mật khẩu hay dữ liệu của khách.
