---
name: knowledge
description: Xem và duyệt bài học (knowledge) của workspace oqa - bài học draft do agent ghi, bài đã duyệt được đưa vào các lần chạy sau.
argument-hint: "[workspace] [list | approve <id> | approve-all]"
---

# /odoo-test:knowledge

1. `oqa knowledge list --ws NAME --status draft` để xem bài chờ duyệt (đổi `--status approved` hoặc `all` khi cần).
2. Đọc từng bài với người dùng. Bài nào chỉ đúng một lần chạy, hoặc suy từ dữ liệu test, thì khuyên không duyệt.
3. Chỉ duyệt khi người dùng đồng ý:
   - một bài: `oqa knowledge approve --ws NAME --id ID`;
   - tất cả: `oqa knowledge approve --ws NAME --all`.
4. Thêm bài mới: `oqa knowledge add "<nội dung>" --ws NAME --model MODEL [--screen XMLID]` (lưu ở dạng draft).
5. Bài đã duyệt nằm trong brief của mọi case sau có cùng model hoặc màn hình. Sitemap thì không đổi: lệnh `oqa sitemap build --ws NAME` chỉ cần chạy khi Odoo đổi menu, view hoặc module.
