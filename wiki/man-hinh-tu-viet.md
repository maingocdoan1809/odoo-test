---
slug: man-hinh-tu-viet
scope: oqa analyze, recipe, ui
updated: 2026-12-23
---

# Màn hình tự viết: một lệnh playwright, analyze khảo sát bố cục

Doan chốt ngày 2026-12-23, thay quyết định cùng ngày (thêm thao tác riêng cho từng loại widget). Đã làm. D0064 đã chạy lại bằng hai lệnh này ngày 2026-12-23.

## Đã chốt

1. Không sinh nhiều tool cho màn hình custom. Chỉ `playwright` và `expect.playwright`, code tùy ý trên browser đang mở.
2. Analyze phải nắm vị trí, thuộc tính, selector trước khi viết script, bằng `oqa browser map`.
3. Code Odoo base không bị sửa vì màn hình custom. CSS selector được dùng trong hai lệnh này.

**Why:** màn hình dashboard do người viết, không cố định selector hay cấu trúc. Thao tác viết theo một màn hình không dùng được cho màn hình khác và làm rối phần base.

**How to apply:** thiếu khả năng thì viết code trong recipe, không thêm lệnh. Gotcha từ D0064: nút ẩn đè lên canvas chặn `hover` (dùng `page.mouse.move`), một trang chỉ đặt timezone qua một CDP session (dùng `cdp` có sẵn), `data` nạp ngày giờ theo múi giờ người dùng, browser đang mở giữ code cũ.
