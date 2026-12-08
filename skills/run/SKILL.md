---
name: run
description: Chạy một workbook testcase Odoo từ đầu đến cuối - đọc case, phân tích, người dùng duyệt trên dashboard, chạy song song, chấm lại, báo cáo.
argument-hint: "<workbook.xlsx> [--ws NAME] [--cases AL01,AL03 | 'Sheet!A5:R9'] [--refs BD...]"
---

# /odoo-test:run

Làm đúng các bước ở mục "Run a workbook" trong `../odoo-test/SKILL.md` (đọc file đó trước, không lặp lại ở đây).

Điểm cần nhớ:
- Chưa có workspace hoặc sitemap thì dừng, gợi ý `/odoo-test:init`.
- Sau khi phân tích xong, mở dashboard bằng `/odoo-test:dashboard` cho người dùng. Chỉ người dùng bấm xác nhận. Không dùng `--yes` nếu họ không yêu cầu.
- Mỗi case chạy bằng một sub-agent `oqa-case`. Case lặp lỗi hai lần thì gọi `oqa-advisor`. Case `PASS` nhạy cảm thì gọi `oqa-reviewer`.
- Kết thúc bằng `/odoo-test:status` để báo tổng kết.
