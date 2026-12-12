---
name: run
description: Chạy một workbook testcase Odoo từ đầu đến cuối - đọc case, phân tích, người dùng duyệt trên dashboard, chạy song song, chấm lại, báo cáo.
argument-hint: "<workbook.xlsx> [--ws NAME] [--cases AL01,AL03 | 'Sheet!A5:R9'] [--refs BD...]"
---

# /odoo-test:run

Làm đúng các bước ở mục "Run a workbook" trong `../odoo-test/SKILL.md` (đọc file đó trước, không lặp lại ở đây).

Điểm cần nhớ:
- Chưa có workspace hoặc sitemap thì dừng, gợi ý `/odoo-test:init`. Nếu workspace đã đăng ký BD và `oqa ws bd status <ws>` báo có file đổi `hashBD` / màn hình `stale`, chạy `oqa ws bd sync <ws>` trước khi phân tích.
- Ngay sau `oqa session new`, bật công cụ Monitor trên `oqa session watch --session S --stream --follow` rồi báo người dùng một dòng "monitor đang chạy". Mọi thao tác trên dashboard sẽ đến như từng dòng sự kiện; Monitor hết hạn thì bật lại cùng lệnh.
- Sau khi phân tích xong, mở dashboard bằng `/odoo-test:dashboard` cho người dùng. Chỉ người dùng bấm xác nhận. Không dùng `--yes` nếu họ không yêu cầu.
- Bật các worker `oqa-case` đợi `session claim` trước khi người dùng xác nhận. Case lặp lỗi hai lần thì gọi `oqa-advisor`. Case `PASS` nhạy cảm thì gọi `oqa-reviewer`.
- Kết thúc bằng `/odoo-test:status` để báo tổng kết.
