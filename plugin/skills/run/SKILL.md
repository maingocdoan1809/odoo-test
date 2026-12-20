---
name: run
description: Chạy một workbook testcase Odoo từ đầu đến cuối - đọc case, phân tích, người dùng duyệt trên dashboard, viết script theo nhóm, chạy chung một browser, báo cáo.
argument-hint: "<workbook.xlsx> [--ws NAME] [--cases AL01,AL03 | 'Sheet!A5:R9'] [--refs BD...]"
---

# /odoo-test:run

Làm đúng các bước ở mục "Run a workbook" trong `../odoo-test/SKILL.md` (đọc file đó trước, không lặp lại ở đây).

Điểm cần nhớ:
- Chưa có workspace hoặc sitemap thì dừng, gợi ý `/odoo-test:init`. Nếu `oqa ws bd status <ws>` báo `hashBD` đổi, chạy `oqa ws bd sync <ws>` trước khi phân tích.
- Không có agent theo từng case. Bạn tự viết script, `oqa batch` chạy và ghi bằng chứng từng bước lên dashboard.
- Chỉ người dùng bấm xác nhận trên dashboard. Không dùng `--yes` nếu họ không yêu cầu.
- Kết thúc bằng `/odoo-test:status` để báo tổng kết.
